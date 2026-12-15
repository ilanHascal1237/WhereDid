"""Non-blocking event writer for the ``events`` collection.

Requests only append to a bounded in-memory queue; a daemon thread batches
inserts into Mongo every couple of seconds. If the queue is full, the daily
cap is hit, or Mongo is down, events are dropped (counted, never raised):
analytics must never slow down or break gameplay.

Privacy: the raw client id / IP / user agent only ever live in this queue.
The writer replaces them with ``c`` = sha256(salt | date | identity)[:16].
Because the date is part of the hash, the same person gets an unrelated id
each day: enough for daily-active counts, useless for tracking.
"""
import hashlib
import logging
import os
import queue
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from app.db import MongoDB
from .events import today

logger = logging.getLogger(__name__)

EVENTS_COLLECTION = "events"
META_COLLECTION = "analytics_meta"

# Abuse guards (Atlas M0 holds 512 MB in total, shared with the game data):
# - per day, all clients: ANALYTICS_MAX_EVENTS_PER_DAY
# - per day, one client (IPv4 address or IPv6 /64): ANALYTICS_MAX_EVENTS_PER_CLIENT_PER_DAY
# - stored in total: ANALYTICS_MAX_STORED_EVENTS. Checked every few minutes;
#   above it, new events are dropped until the TTL index frees space.
DEFAULT_MAX_EVENTS_PER_DAY = 50_000
DEFAULT_MAX_EVENTS_PER_CLIENT_PER_DAY = 500
DEFAULT_MAX_STORED_EVENTS = 1_000_000
STORAGE_CHECK_INTERVAL = 600  # seconds
# Distinct clients tracked per day; past this, events from new clients are dropped.
MAX_TRACKED_CLIENTS = 100_000


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def enabled() -> bool:
    return os.getenv("ANALYTICS_ENABLED", "true").lower() != "false"


def ttl_days(event_type: str) -> int:
    # Per-guess events are the bulk of the volume, so they expire sooner.
    if event_type == "guess":
        return _int_env("ANALYTICS_GUESS_TTL_DAYS", 30)
    return _int_env("ANALYTICS_TTL_DAYS", 90)


def get_events_collection():
    return MongoDB.get_db()[EVENTS_COLLECTION]


def _get_meta_collection():
    return MongoDB.get_db()[META_COLLECTION]


_salt: Optional[str] = None
_salt_lock = threading.Lock()


def get_salt() -> str:
    """ANALYTICS_SALT if set; otherwise a random salt persisted once in Mongo
    so hashes stay stable across restarts (free instances restart often)."""
    global _salt
    if _salt:
        return _salt
    with _salt_lock:
        if _salt:
            return _salt
        env = os.getenv("ANALYTICS_SALT")
        if env:
            _salt = env
            return _salt
        try:
            meta = _get_meta_collection()
            meta.update_one({"_id": "salt"}, {"$setOnInsert": {"v": secrets.token_hex(16)}}, upsert=True)
            _salt = meta.find_one({"_id": "salt"})["v"]
        except Exception:
            logger.warning("analytics: could not load salt from Mongo; using a per-process salt")
            _salt = secrets.token_hex(16)
        return _salt


def client_hash(day: str, client_id: str = "", ip: str = "", user_agent: str = "", salt: Optional[str] = None) -> str:
    basis = f"c:{client_id}" if client_id else f"i:{ip}|{user_agent}"
    raw = f"{salt or get_salt()}|{day}|{basis}".encode("utf-8", "ignore")
    return hashlib.sha256(raw).hexdigest()[:16]


def ensure_indexes(coll) -> None:
    # TTL: each doc carries its own expiry (guesses 30d, others 90d)
    coll.create_index("exp", expireAfterSeconds=0)
    coll.create_index([("d", 1), ("t", 1)])


class EventWriter:
    def __init__(self, maxsize: int = 2000, batch_size: int = 200, interval: float = 2.0):
        self.queue: "queue.Queue" = queue.Queue(maxsize=maxsize)
        self.batch_size = batch_size
        self.interval = interval
        self.stats = {"queued": 0, "written": 0, "dropped": 0, "failed": 0, "last_write": None, "last_error": None}
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._indexes_ready = False
        self._day = None
        self._day_count = 0
        self._client_counts: dict = {}
        self._last_warn = 0.0
        self._storage_checked = 0.0
        self._storage_full = False

    def enqueue(self, doc: dict, client_id: str = "", ip: str = "", user_agent: str = "") -> bool:
        if not enabled():
            return False
        from app.ratelimit import rate_limit_key  # local import: avoids a config import cycle

        who = rate_limit_key(ip) if ip else f"c:{client_id}"
        with self._lock:
            d = today()
            if d != self._day:
                self._day, self._day_count, self._client_counts = d, 0, {}
            per_client = self._client_counts.get(who, 0)
            if (self._day_count >= _int_env("ANALYTICS_MAX_EVENTS_PER_DAY", DEFAULT_MAX_EVENTS_PER_DAY)
                    or per_client >= _int_env("ANALYTICS_MAX_EVENTS_PER_CLIENT_PER_DAY",
                                              DEFAULT_MAX_EVENTS_PER_CLIENT_PER_DAY)
                    or (per_client == 0 and len(self._client_counts) >= MAX_TRACKED_CLIENTS)):
                self.stats["dropped"] += 1
                return False
            self._day_count += 1
            self._client_counts[who] = per_client + 1
        try:
            self.queue.put_nowait((doc, client_id, ip, user_agent))
        except queue.Full:
            self.stats["dropped"] += 1
            return False
        self.stats["queued"] += 1
        self._ensure_thread()
        return True

    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            with self._lock:
                if self._thread is None or not self._thread.is_alive():
                    self._thread = threading.Thread(target=self._run, name="analytics-writer", daemon=True)
                    self._thread.start()

    def _run(self) -> None:
        while True:
            try:
                first = self.queue.get(timeout=30)
            except queue.Empty:
                continue
            time.sleep(self.interval)  # let a batch accumulate
            items = [first] + self._drain(self.batch_size - 1)
            self._write(items)

    def _drain(self, n: int) -> list:
        items = []
        while len(items) < n:
            try:
                items.append(self.queue.get_nowait())
            except queue.Empty:
                break
        return items

    def flush(self) -> int:
        """Synchronously write everything queued (used by tests/shutdown)."""
        total = 0
        while True:
            items = self._drain(self.batch_size)
            if not items:
                return total
            total += self._write(items)

    def _write(self, items: list) -> int:
        now = datetime.now(timezone.utc)
        docs = []
        for doc, client_id, ip, ua in items:
            doc = dict(doc)
            if client_id or ip or ua:
                doc["c"] = client_hash(doc.get("d") or today().isoformat(), client_id, ip, ua)
            doc["exp"] = now + timedelta(days=ttl_days(doc.get("t")))
            docs.append(doc)
        try:
            coll = get_events_collection()
            if not self._indexes_ready:
                ensure_indexes(coll)
                self._indexes_ready = True
            if self._over_storage_cap(coll):
                self.stats["dropped"] += len(docs)
                return 0
            coll.insert_many(docs, ordered=False)
            self.stats["written"] += len(docs)
            self.stats["last_write"] = time.time()
            return len(docs)
        except Exception as exc:
            self.stats["failed"] += len(docs)
            self.stats["last_error"] = f"{type(exc).__name__}: {exc}"[:200]
            if time.time() - self._last_warn > 60:
                self._last_warn = time.time()
                logger.warning("analytics: failed to write %d events: %s", len(docs), self.stats["last_error"])
            return 0

    def _over_storage_cap(self, coll) -> bool:
        """True while the events collection holds more than
        ANALYTICS_MAX_STORED_EVENTS documents. Re-checked every
        STORAGE_CHECK_INTERVAL seconds (a metadata count, not a scan)."""
        if time.time() - self._storage_checked >= STORAGE_CHECK_INTERVAL:
            self._storage_checked = time.time()
            cap = _int_env("ANALYTICS_MAX_STORED_EVENTS", DEFAULT_MAX_STORED_EVENTS)
            full = coll.estimated_document_count() >= cap
            if full and not self._storage_full:
                logger.warning("analytics: events collection is at its cap (%d documents); "
                               "dropping new events until old ones expire", cap)
            self._storage_full = full
        return self._storage_full

    def status(self) -> dict:
        return {**self.stats, "pending": self.queue.qsize(), "enabled": enabled(),
                "today_count": self._day_count, "clients_today": len(self._client_counts),
                "storage_full": self._storage_full}


writer = EventWriter()

"""Save the traces worth keeping to MongoDB, so they survive restarts.

The in-memory ``TraceStore`` resets on every deploy or restart. This module
hangs off ``TraceStore.on_finish`` and copies a small subset of finished
traces into the ``traces`` collection:

- errors: status >= 500, a trace error, or any span with an error
- slow requests: ``duration_ms >= TRACE_PERSIST_SLOW_MS`` (default 500)
- background jobs (e.g. the ESPN sync)

Normal fast requests stay in memory only. Each saved doc expires after
``TRACE_PERSIST_TTL_DAYS`` (default 14) through a TTL index.

Like the analytics writer, requests only append to a bounded queue; a daemon
thread batches inserts. A full queue, the hourly cap, the stored-document cap
or a Mongo outage drops traces (counted, never raised). The writer thread
has no active trace, so its own inserts are never traced.

Atlas M0 holds 512 MB in total. A trace is about 1-2 KB with its spans, so
the default caps (300 an hour, 20,000 stored) keep this under ~40 MB.
"""
import logging
import os
import queue
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import List, Optional

logger = logging.getLogger(__name__)

TRACES_COLLECTION = "traces"
STORAGE_CHECK_INTERVAL = 600  # seconds

DEFAULT_SLOW_MS = 500
DEFAULT_TTL_DAYS = 14
DEFAULT_MAX_PER_HOUR = 300
DEFAULT_MAX_STORED = 20_000


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def enabled() -> bool:
    return os.getenv("TRACE_PERSIST_ENABLED", "true").lower() != "false"


def is_error(t: dict) -> bool:
    return bool((t.get("status") or 0) >= 500 or t.get("error") or t.get("error_spans"))


def reason(t: dict) -> Optional[str]:
    """Why a finished trace should be saved, or None to keep it in memory only."""
    if is_error(t):
        return "error"
    if t.get("kind") == "job":
        return "job"
    if (t.get("duration_ms") or 0) >= _int_env("TRACE_PERSIST_SLOW_MS", DEFAULT_SLOW_MS):
        return "slow"
    return None


def get_traces_collection():
    from app.db import MongoDB  # local import: app.db imports config, keep this package light

    return MongoDB.get_db()[TRACES_COLLECTION]


def ensure_indexes(coll) -> None:
    coll.create_index("exp", expireAfterSeconds=0)
    coll.create_index([("start", -1)])


class TraceWriter:
    def __init__(self, maxsize: int = 500, batch_size: int = 100, interval: float = 5.0):
        self.queue: "queue.Queue" = queue.Queue(maxsize=maxsize)
        self.batch_size = batch_size
        self.interval = interval
        self.stats = {"queued": 0, "written": 0, "dropped": 0, "failed": 0,
                      "last_write": None, "last_error": None}
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._indexes_ready = False
        self._hour: Optional[int] = None
        self._hour_count = 0
        self._last_warn = 0.0
        self._storage_checked = 0.0
        self._storage_full = False

    # Called from TraceStore.on_finish for every finished trace.
    def on_finish(self, trace_dict: dict) -> None:
        why = reason(trace_dict)
        if why:
            self.enqueue(trace_dict, why)

    def enqueue(self, trace_dict: dict, why: str) -> bool:
        if not enabled():
            return False
        with self._lock:
            hour = int(time.time() // 3600)
            if hour != self._hour:
                self._hour, self._hour_count = hour, 0
            if self._hour_count >= _int_env("TRACE_PERSIST_MAX_PER_HOUR", DEFAULT_MAX_PER_HOUR):
                self.stats["dropped"] += 1
                return False
            self._hour_count += 1
        try:
            self.queue.put_nowait((trace_dict, why))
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
                    self._thread = threading.Thread(target=self._run, name="trace-writer", daemon=True)
                    self._thread.start()

    def _run(self) -> None:
        # Make sure this thread never adds its own inserts to a request's trace,
        # even on Pythons where new threads inherit the starting context.
        from .tracing import _span_var, _trace_var
        _trace_var.set(None)
        _span_var.set(None)
        while True:
            try:
                first = self.queue.get(timeout=30)
            except queue.Empty:
                continue
            time.sleep(self.interval)  # let a batch accumulate
            self._write([first] + self._drain(self.batch_size - 1))

    def _drain(self, n: int) -> list:
        items = []
        while len(items) < n:
            try:
                items.append(self.queue.get_nowait())
            except queue.Empty:
                break
        return items

    def flush(self) -> int:
        """Synchronously write everything queued (used by tests)."""
        total = 0
        while True:
            items = self._drain(self.batch_size)
            if not items:
                return total
            total += self._write(items)

    def _write(self, items: list) -> int:
        exp = datetime.now(timezone.utc) + timedelta(days=_int_env("TRACE_PERSIST_TTL_DAYS", DEFAULT_TTL_DAYS))
        docs = []
        for t, why in items:
            doc = dict(t)
            doc.pop("seq", None)
            doc["_id"] = t["trace_id"]
            doc["reason"] = why
            doc["is_error"] = is_error(t)
            doc["exp"] = exp
            docs.append(doc)
        try:
            coll = get_traces_collection()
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
                logger.warning("traces: failed to save %d traces: %s", len(docs), self.stats["last_error"])
            return 0

    def _over_storage_cap(self, coll) -> bool:
        if time.time() - self._storage_checked >= STORAGE_CHECK_INTERVAL:
            self._storage_checked = time.time()
            cap = _int_env("TRACE_PERSIST_MAX_STORED", DEFAULT_MAX_STORED)
            full = coll.estimated_document_count() >= cap
            if full and not self._storage_full:
                logger.warning("traces: collection is at its cap (%d documents); "
                               "not saving new traces until old ones expire", cap)
            self._storage_full = full
        return self._storage_full

    def status(self) -> dict:
        return {**self.stats, "pending": self.queue.qsize(), "enabled": enabled(),
                "this_hour": self._hour_count, "storage_full": self._storage_full,
                "ttl_days": _int_env("TRACE_PERSIST_TTL_DAYS", DEFAULT_TTL_DAYS),
                "slow_ms": _int_env("TRACE_PERSIST_SLOW_MS", DEFAULT_SLOW_MS)}


writer = TraceWriter()


def _clean(doc: dict) -> dict:
    doc = dict(doc)
    doc.pop("_id", None)
    doc.pop("exp", None)
    doc.pop("is_error", None)
    doc["saved"] = True
    return doc


def list_saved(limit: int = 50, before: Optional[float] = None, route: Optional[str] = None,
               min_ms: Optional[float] = None, errors_only: bool = False,
               request_id: Optional[str] = None) -> List[dict]:
    """Saved trace summaries, newest first. ``before`` is a ``start`` timestamp."""
    query: dict = {}
    if before is not None:
        query["start"] = {"$lt": before}
    if route:
        query["name"] = {"$regex": re.escape(route), "$options": "i"}
    if min_ms is not None:
        query["duration_ms"] = {"$gte": min_ms}
    if errors_only:
        query["is_error"] = True
    if request_id:
        query["request_id"] = request_id
    cursor = get_traces_collection().find(query, {"spans": 0}).sort("start", -1).limit(limit)
    out = []
    for d in cursor:
        d = _clean(d)
        d.pop("spans", None)
        out.append(d)
    return out


def get_saved(trace_id: str) -> Optional[dict]:
    doc = get_traces_collection().find_one({"_id": trace_id})
    return _clean(doc) if doc else None

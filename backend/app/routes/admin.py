"""Owner-only admin API: overview, request metrics, logs, traces, analytics.

Auth: ``Authorization: Bearer <ADMIN_TOKEN>`` (header only, never a query
parameter), compared in constant time. If ``ADMIN_TOKEN`` is unset every
route here returns 404, as if it didn't exist.

Lockout: after 10 bad tokens a client (an IPv4 address or an IPv6 /64) gets
429 for every admin request, including one with the right token, until its
bucket refills (1 attempt per 6 s). Checking the lockout *before* the token
is what makes it a real limit: otherwise a guesser could ignore the 429s and
still be let in by a correct guess. A global cap on failures from all
clients stops an attacker who rotates IPs; while it's tripped, admin is
locked for everyone (the game is unaffected). Production also requires
ADMIN_TOKEN to be at least 32 characters (app/config.py).

All responses are bounded: list endpoints cap ``limit`` and analytics caps
the date range at 90 days.
"""
import hashlib
import hmac
import logging
import os
import platform
import sys
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.analytics import aggregations
from app.analytics.ratelimit import RateLimiter
from app.analytics.store import get_events_collection, writer
from app.db import MongoDB, get_daily_challenges_collection, get_players_collection
from app.observability import (
    STARTED_AT, current_client, log_store, metrics_registry, otel, persist, trace_store,
)
from app.analytics.events import today
from app.ratelimit import rate_limit_key

logger = logging.getLogger(__name__)

COMMIT_ENV_VARS = ("GIT_SHA", "RAILWAY_GIT_COMMIT_SHA", "RENDER_GIT_COMMIT")

_failed_auth = RateLimiter(rate_per_min=10, burst=10, max_keys=2000)
# All clients together: 60 failures in a burst, then 30 a minute.
_failed_auth_global = RateLimiter(rate_per_min=30, burst=60, max_keys=1)
_GLOBAL = "all"
_db_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="admin-db")
_cache: dict = {}


def require_admin(request: Request) -> None:
    expected = os.getenv("ADMIN_TOKEN") or ""
    if not expected:
        raise HTTPException(status_code=404, detail="Not Found")
    key = rate_limit_key(current_client().ip or "unknown")
    # Locked out: refuse before looking at the token, so a correct guess
    # made during the lockout doesn't get in either.
    if _failed_auth.blocked(key) or _failed_auth_global.blocked(_GLOBAL):
        raise HTTPException(status_code=429, detail="Too many attempts", headers={"Retry-After": "60"})
    auth = request.headers.get("authorization") or ""
    scheme, _, token = auth.partition(" ")
    # Hash both sides so compare_digest sees equal-length inputs (no length leak)
    ok = scheme.lower() == "bearer" and hmac.compare_digest(
        hashlib.sha256(token.strip().encode("utf-8", "surrogateescape")).digest(),
        hashlib.sha256(expected.encode()).digest(),
    )
    if ok:
        return
    _failed_auth.allow(key)
    _failed_auth_global.allow(_GLOBAL)
    raise HTTPException(status_code=401, detail="Invalid admin token", headers={"WWW-Authenticate": "Bearer"})


router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)],
                   include_in_schema=False)


def _commit() -> Optional[str]:
    return next((os.getenv(v) for v in COMMIT_ENV_VARS if os.getenv(v)), None)


def _rss_mb() -> Optional[float]:
    try:  # Linux: current RSS
        with open("/proc/self/statm") as f:
            pages = int(f.read().split()[1])
        return round(pages * os.sysconf("SC_PAGE_SIZE") / 1_048_576, 1)
    except Exception:
        pass
    try:  # fallback: peak RSS (KB on Linux, bytes on macOS)
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(peak / (1_048_576 if sys.platform == "darwin" else 1024), 1)
    except Exception:
        return None


def _with_timeout(fn, timeout: float = 2.5):
    return _db_pool.submit(fn).result(timeout=timeout)


def _db_status() -> dict:
    start = time.perf_counter()
    try:
        _with_timeout(lambda: MongoDB.get_db().command("ping"))
        return {"ok": True, "latency_ms": round((time.perf_counter() - start) * 1000, 1)}
    except FutureTimeout:
        return {"ok": False, "error": "ping timed out"}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]}


def _espn_data() -> dict:
    cached = _cache.get("espn")
    if cached and time.time() - cached[0] < 60:
        return cached[1]

    def query():
        players = get_players_collection()
        newest = players.find_one({"source": "espn"}, sort=[("updated_at", -1)], projection={"updated_at": 1})
        counts = {r["_id"] or "unknown": r["n"] for r in players.aggregate(
            [{"$group": {"_id": "$league", "n": {"$sum": 1}}}], maxTimeMS=3000)}
        return {
            "last_synced_at": newest["updated_at"].isoformat() if newest and newest.get("updated_at") else None,
            "players": counts,
            "total_players": sum(counts.values()),
        }

    try:
        data = _with_timeout(query, 4)
    except Exception as exc:
        data = {"error": f"{type(exc).__name__}: {exc}"[:200]}
    _cache["espn"] = (time.time(), data)
    return data


def _job_summary(name: str) -> Optional[dict]:
    t = trace_store.jobs.get(name)
    if not t:
        return None
    return {"at": t["start"], "duration_ms": t["duration_ms"], "ok": not t["error"],
            "error": t["error"], "trace_id": t["trace_id"]}


@router.get("/overview")
def overview(request: Request):
    db = _db_status()
    espn = _espn_data() if db["ok"] else {"error": "database unavailable"}
    espn["last_run"] = _job_summary("espn.sync_players")
    return {
        "status": "ok" if db["ok"] else "degraded",
        "now": time.time(),
        "started_at": STARTED_AT,
        "uptime_s": round(time.time() - STARTED_AT),
        "version": request.app.version,
        "commit": _commit(),
        "python": platform.python_version(),
        "memory_rss_mb": _rss_mb(),
        "db": db,
        "espn": espn,
        "requests": {
            "last_5m": metrics_registry.totals("5m"),
            "last_1h": metrics_registry.totals("1h"),
            "series_60m": metrics_registry.timeseries(minutes=60, bucket_minutes=1),
            "series_24h": metrics_registry.timeseries(minutes=1440, bucket_minutes=30),
        },
        "buffers": {
            "logs": {"size": len(log_store.recent), "capacity": log_store.recent.capacity},
            "problems": {"size": len(log_store.problems), "capacity": log_store.problems.capacity},
            "traces": {"size": len(trace_store.buffer), "capacity": trace_store.buffer.capacity},
        },
        "recent_errors": len(log_store.query(level="ERROR", limit=500)["items"]),
        "analytics": writer.status(),
        "otel": otel.status(),
        "saved_traces": persist.writer.status(),
    }


@router.get("/metrics")
def metrics(
    window: str = Query("1h", pattern="^(5m|1h|24h)$"),
    minutes: int = Query(60, ge=5, le=1440),
    bucket: int = Query(1, ge=1, le=60),
):
    return {
        "window": window,
        "totals": metrics_registry.totals(window),
        "routes": metrics_registry.routes(window),
        "series": metrics_registry.timeseries(minutes=minutes, bucket_minutes=bucket),
    }


@router.get("/logs")
def logs(
    level: Optional[str] = Query(None, max_length=10),
    q: Optional[str] = Query(None, max_length=200),
    request_id: Optional[str] = Query(None, max_length=64),
    trace_id: Optional[str] = Query(None, max_length=64),
    after: Optional[int] = Query(None, ge=0),
    before: Optional[int] = Query(None, ge=0),
    limit: int = Query(200, ge=1, le=500),
):
    return log_store.query(level=level, q=q, request_id=request_id, trace_id=trace_id,
                           after=after, before=before, limit=limit)


@router.get("/traces")
def traces(
    limit: int = Query(50, ge=1, le=200),
    before: Optional[float] = Query(None, ge=0),
    route: Optional[str] = Query(None, max_length=200),
    min_ms: Optional[float] = Query(None, ge=0),
    errors: bool = False,
    request_id: Optional[str] = Query(None, max_length=64),
    saved: bool = False,
):
    """In-memory traces by default. With ``saved=true``, the error, slow and
    job traces kept in Mongo (see app/observability/persist.py); there
    ``before`` is a start timestamp rather than a sequence number."""
    jobs = {k: _job_summary(k) for k in trace_store.jobs}
    if saved:
        try:
            items = _with_timeout(lambda: persist.list_saved(
                limit=limit, before=before, route=route, min_ms=min_ms,
                errors_only=errors, request_id=request_id))
        except Exception:
            logger.warning("admin: could not read saved traces", exc_info=True)
            raise HTTPException(status_code=503, detail="Saved traces are unavailable (database error)")
        return {"items": items, "saved": True, "persist": persist.writer.status(),
                "next_before": items[-1]["start"] if len(items) == limit else None, "jobs": jobs}
    items = trace_store.list(limit=limit, before=int(before) if before is not None else None, route=route,
                             min_ms=min_ms, errors_only=errors, request_id=request_id)
    return {"items": items, "saved": False, "capacity": trace_store.buffer.capacity,
            "size": len(trace_store.buffer), "persist": persist.writer.status(),
            "next_before": items[-1]["seq"] if len(items) == limit else None, "jobs": jobs}


@router.get("/traces/{trace_id}")
def trace_detail(trace_id: str):
    t = trace_store.get(trace_id[:64])
    if not t:
        try:
            t = _with_timeout(lambda: persist.get_saved(trace_id[:64]))
        except Exception:
            logger.warning("admin: could not read a saved trace", exc_info=True)
            t = None
    if not t:
        raise HTTPException(status_code=404, detail="Trace not found (it may have aged out of memory and wasn't saved)")
    related = log_store.query(trace_id=t["trace_id"], limit=100)["items"]
    if not related and t.get("request_id"):
        related = log_store.query(request_id=t["request_id"], limit=100)["items"]
    return {"trace": t, "logs": list(reversed(related))}


def _parse_range(frm: Optional[str], to: Optional[str], days: Optional[int] = None):
    try:
        end = date.fromisoformat(to) if to else today()
        start = date.fromisoformat(frm) if frm else end - timedelta(days=(days or 30) - 1)
    except ValueError:
        raise HTTPException(status_code=400, detail="Dates must be YYYY-MM-DD")
    if start > end:
        raise HTTPException(status_code=400, detail="'from' must be on or before 'to'")
    if (end - start).days + 1 > aggregations.MAX_RANGE_DAYS:
        raise HTTPException(status_code=400, detail=f"Range is limited to {aggregations.MAX_RANGE_DAYS} days")
    return start.isoformat(), end.isoformat()


@router.get("/analytics")
def analytics(
    frm: Optional[str] = Query(None, alias="from", max_length=10),
    to: Optional[str] = Query(None, max_length=10),
    days: Optional[int] = Query(None, ge=1, le=90),
    min_plays: int = Query(3, ge=1, le=1000),
):
    start, end = _parse_range(frm, to, days)
    try:
        return aggregations.run(start, end, get_events_collection(), get_players_collection(),
                                get_daily_challenges_collection(), min_plays=min_plays)
    except Exception as exc:
        # Still a 503 for the dashboard, but logged, so a coding error in the
        # aggregations doesn't pass for a database outage.
        logger.exception("admin: analytics aggregation failed")
        raise HTTPException(status_code=503, detail=f"Analytics unavailable: {type(exc).__name__}")

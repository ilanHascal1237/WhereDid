"""Per-route request metrics with bounded memory.

For each route (``METHOD /template``) we keep:
  - lifetime counters (requests, 5xx errors, 4xx client errors)
  - the most recent ``SAMPLES_PER_ROUTE`` samples ``(ts, duration_ms, status)``
    from which p50/p95/p99 over a rolling window (5 min, 1 h, 24 h) are
    computed on demand.

Plus one global per-minute time series (last 24 h) for sparklines.

Worst case memory: MAX_ROUTES * SAMPLES_PER_ROUTE samples (~40 routes in this
app, ~70 bytes per tuple) plus 1,440 minute buckets: well under 5 MB.
"""
import math
import threading
import time
from collections import deque
from typing import Dict, Iterable, List, Optional, Sequence

SAMPLES_PER_ROUTE = 1024
MAX_ROUTES = 200
TIMESERIES_MINUTES = 24 * 60
OVERFLOW_ROUTE = "OTHER <overflow>"
WINDOWS = {"5m": 300, "1h": 3600, "24h": 86400}


def percentile(values: Sequence[float], p: float) -> Optional[float]:
    """Percentile with linear interpolation between closest ranks (the same
    definition as numpy's default). ``p`` is in [0, 100]. Returns None for an
    empty input."""
    if not values:
        return None
    if not 0 <= p <= 100:
        raise ValueError("p must be between 0 and 100")
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (p / 100) * (len(ordered) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return float(ordered[lo])
    frac = rank - lo
    return ordered[lo] + (ordered[hi] - ordered[lo]) * frac


def summarize(durations: Iterable[float]) -> dict:
    values = list(durations)
    return {
        "p50": _round(percentile(values, 50)),
        "p95": _round(percentile(values, 95)),
        "p99": _round(percentile(values, 99)),
        "max": _round(max(values)) if values else None,
        "avg": _round(sum(values) / len(values)) if values else None,
    }


def _round(v: Optional[float]) -> Optional[float]:
    return None if v is None else round(v, 2)


class RouteStats:
    __slots__ = ("count", "errors", "client_errors", "samples", "last_seen")

    def __init__(self):
        self.count = 0
        self.errors = 0
        self.client_errors = 0
        self.samples: deque = deque(maxlen=SAMPLES_PER_ROUTE)
        self.last_seen = 0.0


class MetricsRegistry:
    def __init__(self):
        self._lock = threading.Lock()
        self._routes: Dict[str, RouteStats] = {}
        # minute bucket -> [minute_epoch, count, errors, sum_ms, max_ms]
        self._series: deque = deque(maxlen=TIMESERIES_MINUTES)

    def record(self, route: str, status: int, duration_ms: float, now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        is_error = status >= 500
        with self._lock:
            stats = self._routes.get(route)
            if stats is None:
                if len(self._routes) >= MAX_ROUTES:
                    route = OVERFLOW_ROUTE
                    stats = self._routes.get(route)
                if stats is None:
                    stats = self._routes[route] = RouteStats()
            stats.count += 1
            if is_error:
                stats.errors += 1
            elif status >= 400:
                stats.client_errors += 1
            stats.samples.append((now, duration_ms, status))
            stats.last_seen = now

            minute = int(now // 60) * 60
            if self._series and self._series[-1][0] == minute:
                b = self._series[-1]
                b[1] += 1
                b[2] += int(is_error)
                b[3] += duration_ms
                b[4] = max(b[4], duration_ms)
            elif not self._series or self._series[-1][0] < minute:
                self._series.append([minute, 1, int(is_error), duration_ms, duration_ms])

    def routes(self, window: str = "1h", now: Optional[float] = None) -> List[dict]:
        """One row per route with rolling-window latency percentiles."""
        now = time.time() if now is None else now
        seconds = WINDOWS.get(window, WINDOWS["1h"])
        cutoff = now - seconds
        with self._lock:
            items = [(r, s.count, s.errors, s.client_errors, s.last_seen, list(s.samples)) for r, s in self._routes.items()]
        rows = []
        for route, count, errors, client_errors, last_seen, samples in items:
            recent = [smp for smp in samples if smp[0] >= cutoff]
            durations = [smp[1] for smp in recent]
            w_errors = sum(1 for smp in recent if smp[2] >= 500)
            w_client = sum(1 for smp in recent if 400 <= smp[2] < 500)
            # If the sample buffer is full and its oldest sample is newer than
            # the cutoff, the window is only partially covered.
            truncated = len(samples) == SAMPLES_PER_ROUTE and samples[0][0] > cutoff
            method, _, template = route.partition(" ")
            rows.append({
                "route": route,
                "method": method,
                "path": template,
                "window": window,
                "requests": len(recent),
                "errors": w_errors,
                "client_errors": w_client,
                "error_rate": round(w_errors / len(recent), 4) if recent else 0.0,
                "rpm": round(len(recent) / (seconds / 60), 3),
                "latency_ms": summarize(durations),
                "sampled": truncated,
                "total_requests": count,
                "total_errors": errors,
                "total_client_errors": client_errors,
                "last_seen": last_seen,
            })
        rows.sort(key=lambda r: (-r["requests"], r["route"]))
        return rows

    def timeseries(self, minutes: int = 60, bucket_minutes: int = 1, now: Optional[float] = None) -> List[dict]:
        """Requests, errors and avg/max latency per bucket, oldest first,
        with empty buckets filled in so sparklines have a stable x-axis."""
        now = time.time() if now is None else now
        minutes = max(1, min(minutes, TIMESERIES_MINUTES))
        bucket_minutes = max(1, min(bucket_minutes, minutes))
        step = bucket_minutes * 60
        end = int(now // step) * step
        start = end - (minutes // bucket_minutes - 1) * step
        with self._lock:
            series = [list(b) for b in self._series if b[0] >= start]
        buckets = {t: [0, 0, 0.0, 0.0] for t in range(start, end + 1, step)}
        for minute, count, errors, sum_ms, max_ms in series:
            key = int(minute // step) * step
            if key in buckets:
                b = buckets[key]
                b[0] += count
                b[1] += errors
                b[2] += sum_ms
                b[3] = max(b[3], max_ms)
        return [
            {
                "t": t,
                "requests": b[0],
                "errors": b[1],
                "avg_ms": round(b[2] / b[0], 2) if b[0] else None,
                "max_ms": round(b[3], 2) if b[0] else None,
            }
            for t, b in sorted(buckets.items())
        ]

    def totals(self, window: str = "5m", now: Optional[float] = None) -> dict:
        now = time.time() if now is None else now
        cutoff = now - WINDOWS.get(window, 300)
        with self._lock:
            samples = [smp for s in self._routes.values() for smp in s.samples if smp[0] >= cutoff]
        durations = [smp[1] for smp in samples]
        errors = sum(1 for smp in samples if smp[2] >= 500)
        return {
            "window": window,
            "requests": len(samples),
            "errors": errors,
            "error_rate": round(errors / len(samples), 4) if samples else 0.0,
            "latency_ms": summarize(durations),
        }

    def reset(self) -> None:
        with self._lock:
            self._routes.clear()
            self._series.clear()

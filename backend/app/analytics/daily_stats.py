"""Cached public Daily stats for ``GET /game/daily-stats``.

The numbers come from the anonymous ``events`` collection (see store.py), so
no new tracking is involved and the response carries only a few counts.
Each date's result is cached in this process for CACHE_SECONDS, so the
endpoint costs at most three small aggregations per date per minute however
many page loads ask for it.
"""
import threading
import time
from collections import OrderedDict
from typing import Callable, Optional

from . import aggregations
from .store import get_events_collection

CACHE_SECONDS = 60.0
# Dates kept in the cache. Only today and past dates are allowed, and most
# requests are for today, so a small table is plenty.
MAX_CACHED_DATES = 64


class DailyStatsCache:
    def __init__(self, compute: Optional[Callable[[str], dict]] = None, ttl: float = CACHE_SECONDS,
                 max_dates: int = MAX_CACHED_DATES, clock: Callable[[], float] = time.monotonic):
        self._compute = compute or (lambda day: aggregations.run_daily_stats(day, get_events_collection()))
        self.ttl = ttl
        self.max_dates = max_dates
        self._clock = clock
        self._entries: "OrderedDict[str, tuple]" = OrderedDict()  # day -> (computed_at, stats)
        # One computation at a time: on a cold cache, a burst of requests
        # waits for the first one's result instead of each querying Mongo.
        self._lock = threading.Lock()

    def _fresh(self, day: str) -> Optional[dict]:
        entry = self._entries.get(day)
        if entry and self._clock() - entry[0] < self.ttl:
            return entry[1]
        return None

    def get(self, day: str) -> dict:
        stats = self._fresh(day)
        if stats is not None:
            return dict(stats)
        with self._lock:
            stats = self._fresh(day)
            if stats is None:
                stats = self._compute(day)
                self._entries[day] = (self._clock(), stats)
                self._entries.move_to_end(day)
                while len(self._entries) > self.max_dates:
                    self._entries.popitem(last=False)
        return dict(stats)

    def set_test_ttl(self, seconds: float) -> None:
        """End-to-end tests only (TEST_DAILY_STATS_CACHE_SECONDS): shorten the
        cache so a test sees a new finish. load_settings() refuses the setting
        in production; this refuses too, as a second guard."""
        from app.config import get_settings  # local import: keeps this module light for unit tests

        if get_settings().is_production:
            raise RuntimeError("The test daily-stats cache override must never run in production")
        self.ttl = seconds

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


cache = DailyStatsCache()
# The self-reported stat buckets ("Top 15%"), cached the same way. Kept apart
# from `cache` so the counts above stay three small aggregations.
buckets_cache = DailyStatsCache(lambda day: aggregations.run_daily_buckets(day, get_events_collection()))

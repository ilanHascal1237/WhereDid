"""In-memory token-bucket rate limiter with a bounded number of keys.

Used for ``POST /events`` and for failed admin logins. Self-contained so it
doesn't depend on (or collide with) any app-wide rate limiting. Per process
only, which is fine for a single free instance.
"""
import threading
import time
from collections import OrderedDict
from typing import Optional


class RateLimiter:
    def __init__(self, rate_per_min: float, burst: int, max_keys: int = 10_000):
        self.rate = rate_per_min / 60.0
        self.burst = float(burst)
        self.max_keys = max_keys
        self._buckets: "OrderedDict[str, list]" = OrderedDict()
        self._lock = threading.Lock()

    def allow(self, key: str, cost: float = 1.0, now: Optional[float] = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = [self.burst, now]
                self._buckets[key] = bucket
                if len(self._buckets) > self.max_keys:
                    self._buckets.popitem(last=False)  # evict least recently used
            else:
                self._buckets.move_to_end(key)
                tokens, last = bucket
                bucket[0] = min(self.burst, tokens + (now - last) * self.rate)
                bucket[1] = now
            if bucket[0] >= cost:
                bucket[0] -= cost
                return True
            return False

    def blocked(self, key: str, now: Optional[float] = None) -> bool:
        """True if ``key`` has no tokens left right now. Doesn't spend one
        and doesn't create a bucket for an unknown key."""
        now = time.monotonic() if now is None else now
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                return False
            tokens, last = bucket
            return min(self.burst, tokens + (now - last) * self.rate) < 1.0

    def __len__(self) -> int:
        return len(self._buckets)

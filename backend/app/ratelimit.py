"""In-memory, per-IP fixed-window rate limiting.

Good enough for the single Render instance in docs/hosting.md: state lives
in this process, so it resets on deploy and isn't shared between replicas.
If the API ever runs more than one instance, move this to Redis or the edge.
"""

import ipaddress
import math
import threading
import time
from typing import Callable

from fastapi import HTTPException, Request

from app.config import get_settings


class RateLimiter:
    """Allow `limit` hits per `window` seconds per key."""

    # Drop expired entries once the table gets this big, so a flood of
    # distinct IPs can't grow memory without bound.
    SWEEP_THRESHOLD = 10_000

    def __init__(self, limit: int, window: float = 60.0, clock: Callable[[], float] = time.monotonic):
        self.limit = limit
        self.window = window
        self._clock = clock
        self._hits = {}  # key -> (window_start, count)
        self._lock = threading.Lock()

    def hit(self, key: str) -> float:
        """Record a hit. Returns 0 if allowed, else seconds until retry."""
        if self.limit <= 0:
            return 0.0
        now = self._clock()
        with self._lock:
            start, count = self._hits.get(key, (now, 0))
            if now - start >= self.window:
                start, count = now, 0
            if count >= self.limit:
                return max(self.window - (now - start), 0.001)
            self._hits[key] = (start, count + 1)
            if len(self._hits) > self.SWEEP_THRESHOLD:
                self._sweep(now)
            return 0.0

    def _sweep(self, now: float) -> None:
        self._hits = {k: v for k, v in self._hits.items() if now - v[0] < self.window}

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def _valid_ip(value: str):
    """Normalized IP string, or None if `value` isn't an IP address."""
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def client_ip(request: Request) -> str:
    """Best-effort client IP, used as the rate-limit key and in request logs.

    In order:
    1. CLIENT_IP_HEADER, if set and the request carries a valid IP in it.
       On Render use CF-Connecting-IP: Render's edge is Cloudflare, which
       sets it to the connecting client's address and rejects requests
       that try to supply their own (see docs/deploy.md).
    2. With TRUST_PROXY_HEADERS=true, the X-Forwarded-For entry
       TRUSTED_PROXY_HOPS from the right (default 1 = rightmost). Proxies
       append to the header, so entries left of your own proxies are
       client-controlled; the leftmost entry is never trusted by default.
       If the header has fewer entries than expected, it's ignored.
    3. The TCP peer address.

    Leave both off when the app is reachable without a proxy in front, or
    any client could pick its own rate-limit key.
    """
    settings = get_settings()
    if settings.client_ip_header:
        ip = _valid_ip(request.headers.get(settings.client_ip_header, ""))
        if ip:
            return ip
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        hops = [h.strip() for h in forwarded.split(",") if h.strip()]
        if len(hops) >= settings.trusted_proxy_hops:
            ip = _valid_ip(hops[-settings.trusted_proxy_hops])
            if ip:
                return ip
    return request.client.host if request.client else "unknown"


_guess_limiter = None


def get_guess_limiter() -> RateLimiter:
    global _guess_limiter
    if _guess_limiter is None:
        _guess_limiter = RateLimiter(get_settings().guess_rate_limit_per_minute, window=60.0)
    return _guess_limiter


def reset_guess_limiter() -> None:
    """Forget the limiter so it's rebuilt from current settings (tests)."""
    global _guess_limiter
    _guess_limiter = None


async def limit_guesses(request: Request) -> None:
    """FastAPI dependency for the guess endpoints: 429 when over the limit."""
    retry_after = get_guess_limiter().hit(client_ip(request))
    if retry_after:
        raise HTTPException(
            status_code=429,
            detail="Too many guesses. Please slow down and try again shortly.",
            headers={"Retry-After": str(math.ceil(retry_after))},
        )

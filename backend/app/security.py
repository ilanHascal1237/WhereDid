"""Request hardening that applies to every route (see docs/security.md).

Three small pure-ASGI middlewares, installed in main.py:

- ``SecurityHeadersMiddleware``: response headers for a JSON API
  (nosniff, a deny-everything CSP, no referrer, no framing) and
  ``Cache-Control: no-store`` on admin and round-token responses.
- ``BodyLimitMiddleware``: rejects request bodies over MAX_REQUEST_BODY_BYTES
  (413) before anything parses them, and bodies that trickle in slower than
  BODY_READ_TIMEOUT (408). Without it, one 200 MB POST could push the 512 MB
  free instance out of memory.
- ``RateLimitMiddleware``: a per-client token bucket on every request, plus
  a tighter one on the routes that cost the most database work per call.
  The guess endpoints keep their own limit (app/ratelimit.py) on top.

All state is in memory and per process, which matches the single instance
in docs/hosting.md.
"""
import asyncio
import json
import math
from typing import Iterable, Optional

from app.analytics.ratelimit import RateLimiter
from app.config import get_settings

# A JSON API never needs to load anything, run script or be framed.
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"

# Responses that carry a round token, a revealed answer or admin data. They
# must not be kept by the browser or any shared cache.
NO_STORE_PREFIXES = ("/admin", "/game/")

# FastAPI's interactive docs (development only) load scripts from a CDN, so
# they get no CSP from here.
DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")

# Seconds a client gets to send its whole (small) request body.
BODY_READ_TIMEOUT = 10.0

# Routes that run several Mongo queries or scan a candidate list per call.
HEAVY_PATHS = (
    "/game/daily-challenge",
    "/game/daily-stats",
    "/game/endless/next",
    "/game/mascot/next",
    "/players/search",
    "/players/colleges",
    "/ready",
)
# Not limited here: the uptime pinger and CORS preflights.
EXEMPT_PATHS = ("/health",)


def _json_response(status: int, detail: str, headers: Iterable = ()) -> tuple:
    body = json.dumps({"detail": detail}).encode()
    start = {
        "type": "http.response.start",
        "status": status,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            *headers,
        ],
    }
    return start, {"type": "http.response.body", "body": body}


async def _send_json(send, status: int, detail: str, headers: Iterable = ()) -> None:
    start, body = _json_response(status, detail, headers)
    await send(start)
    await send(body)


class SecurityHeadersMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        docs = path.startswith(DOCS_PATHS)
        no_store = path.startswith(NO_STORE_PREFIXES)

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers") or []
                           if k.lower() not in (b"server", b"x-powered-by")]
                names = {k.lower() for k, _ in headers}

                def add(name: bytes, value: bytes):
                    if name not in names:
                        headers.append((name, value))

                add(b"x-content-type-options", b"nosniff")
                add(b"referrer-policy", b"no-referrer")
                add(b"x-frame-options", b"DENY")
                add(b"cross-origin-opener-policy", b"same-origin")
                if not docs:
                    add(b"content-security-policy", API_CSP.encode())
                if no_store:
                    headers = [(k, v) for k, v in headers if k.lower() != b"cache-control"]
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)


class BodyLimitMiddleware:
    """Reads the request body up front (bounded) and replays it to the app.

    Real request bodies here are well under 1 KB, so buffering them costs
    nothing, and it means the 413 is decided before any parser runs, whether
    the client sent a Content-Length or a chunked body.
    """

    def __init__(self, app, max_bytes: Optional[int] = None, timeout: float = BODY_READ_TIMEOUT):
        self.app = app
        self.max_bytes = max_bytes
        self.timeout = timeout

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") in ("GET", "HEAD", "OPTIONS"):
            await self.app(scope, receive, send)
            return
        limit = self.max_bytes or get_settings().max_body_bytes

        declared = None
        for k, v in scope.get("headers") or []:
            if k == b"content-length":
                try:
                    declared = int(v)
                except ValueError:
                    await _send_json(send, 400, "Invalid Content-Length")
                    return
        if declared is not None and declared > limit:
            await _send_json(send, 413, "Request body too large", [(b"connection", b"close")])
            return

        chunks, size = [], 0

        async def read_all():
            nonlocal size
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return message
                body = message.get("body", b"")
                size += len(body)
                if size > limit:
                    return None
                chunks.append(body)
                if not message.get("more_body", False):
                    return message

        try:
            last = await asyncio.wait_for(read_all(), timeout=self.timeout)
        except asyncio.TimeoutError:
            await _send_json(send, 408, "Request body took too long", [(b"connection", b"close")])
            return
        if last is None:
            await _send_json(send, 413, "Request body too large", [(b"connection", b"close")])
            return
        if last["type"] == "http.disconnect":
            return

        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": b"".join(chunks), "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


class RateLimitMiddleware:
    """Per-client token buckets: one for every request, a tighter one for
    HEAVY_PATHS. Clients are keyed like the guess limiter (IPv4 address or
    IPv6 /64, from the trusted client IP)."""

    def __init__(self, app, per_minute: Optional[int] = None, heavy_per_minute: Optional[int] = None):
        self.app = app
        settings = get_settings()
        self.per_minute = settings.rate_limit_per_minute if per_minute is None else per_minute
        self.heavy_per_minute = (settings.heavy_rate_limit_per_minute
                                 if heavy_per_minute is None else heavy_per_minute)
        # Bursts cover a page load (several calls at once) and quick replays.
        self.all = RateLimiter(rate_per_min=self.per_minute, burst=max(self.per_minute // 2, 1),
                               max_keys=50_000)
        self.heavy = RateLimiter(rate_per_min=self.heavy_per_minute,
                                 burst=max(self.heavy_per_minute // 2, 1), max_keys=50_000)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if path in EXEMPT_PATHS:
            await self.app(scope, receive, send)
            return

        from starlette.requests import Request
        from app.ratelimit import client_ip, rate_limit_key

        key = rate_limit_key(client_ip(Request(scope)))
        rate = None
        if self.per_minute > 0 and not self.all.allow(key):
            rate = self.per_minute
        elif self.heavy_per_minute > 0 and path.startswith(HEAVY_PATHS) and not self.heavy.allow(key):
            rate = self.heavy_per_minute
        if rate is not None:
            retry = str(max(1, math.ceil(60 / rate))).encode()
            await _send_json(send, 429, "Too many requests. Please slow down.", [(b"retry-after", retry)])
            return
        await self.app(scope, receive, send)

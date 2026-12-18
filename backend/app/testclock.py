"""Test-only override of the game date, for end-to-end tests of the daily
rollover.

The API decides which Daily is "today" from its own clock (game_today()),
and a browser test can only move the browser's clock. With
ALLOW_TEST_GAME_DATE=true, a request may send `X-Test-Game-Date: YYYY-MM-DD`
and is then served as if that were today in GAME_TZ: the Daily for that date,
a round token for it, and a nextResetAt at the following midnight. It's per
request, so tests running in parallel against one API don't affect each
other.

It's off unless enabled, and load_settings() refuses to enable it in
production or on a hosting platform (see app/config.py), because anyone could
send the header and play a future day's Daily. The middleware is only
installed when the setting is on, and refuses to be installed in production
as a second guard.
"""

from contextvars import ContextVar
from datetime import date as date_type
import json
import re
from typing import Optional

from app.config import get_settings

HEADER = b"x-test-game-date"
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

_override: ContextVar[Optional[str]] = ContextVar("test_game_date", default=None)


def current_override() -> Optional[str]:
    """The game date this request asked for, or None (the real date)."""
    return _override.get()


def _parse(raw: bytes) -> Optional[str]:
    try:
        value = raw.decode("ascii").strip()
    except UnicodeDecodeError:
        return None
    if not _DATE_RE.fullmatch(value):
        return None
    try:
        date_type.fromisoformat(value)
    except ValueError:
        return None
    return value


class TestGameDateMiddleware:
    """Pure ASGI middleware (so the context variable reaches sync route
    handlers run in the thread pool) that reads X-Test-Game-Date."""

    __test__ = False  # not a pytest test class

    def __init__(self, app):
        if get_settings().is_production:
            raise RuntimeError("The test game-date override must never run in production")
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        raw = next((v for k, v in scope.get("headers", []) if k == HEADER), None)
        if raw is None:
            return await self.app(scope, receive, send)
        value = _parse(raw)
        if value is None:
            body = json.dumps({"detail": "X-Test-Game-Date must be a YYYY-MM-DD date"}).encode()
            await send({
                "type": "http.response.start",
                "status": 400,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode())],
            })
            await send({"type": "http.response.body", "body": body})
            return
        token = _override.set(value)
        try:
            await self.app(scope, receive, send)
        finally:
            _override.reset(token)

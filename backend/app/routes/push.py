"""Daily reminder push notifications (opt-in). See docs/push-notifications.md.

- ``GET  /push/config``       is push on, and the public key browsers subscribe with
- ``POST /push/subscribe``    store or refresh a subscription (also sent after each Daily)
- ``POST /push/unsubscribe``  forget a subscription
- ``POST /push/test``         send one test notification to a stored subscription
- ``POST /push/send-due``     scheduler only (``Authorization: Bearer <PUSH_CRON_TOKEN>``):
                              send today's reminder to everyone due

With the VAPID keys unset, every route except /push/config returns 404 and
/push/config says ``enabled: false``, so the app hides the reminder switch.
"""
import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError

from app.analytics.ratelimit import RateLimiter
from app.config import get_settings
from app.push import reminders, subscriptions
from app.push.subscriptions import SubscriptionError
from app.push.webpush import VapidKeys, send
from app.ratelimit import client_ip, rate_limit_key
from app.services import game_today

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/push", tags=["push"], include_in_schema=False)

MAX_BODY = 4096
# Subscribe/unsubscribe: a player toggles a few times and the app refreshes
# after each Daily and on each visit. Generous for people, tight for a
# script. PUSH_WRITE_RATE_LIMIT_PER_MINUTE (default 20, burst 10) sets it.
_write_limiter = None
# Test notifications: 3 in a burst, then one every 5 minutes.
_test_limiter = RateLimiter(rate_per_min=0.2, burst=3)
# Bad scheduler tokens: same idea as the admin lockout.
_cron_failures = RateLimiter(rate_per_min=5, burst=10, max_keys=2000)


def _keys() -> VapidKeys:
    s = get_settings()
    if not s.push_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    return VapidKeys(s.vapid_public_key, s.vapid_private_key, s.vapid_subject)


def write_limiter() -> Optional[RateLimiter]:
    global _write_limiter
    rate = get_settings().push_write_rate_limit_per_minute
    if rate <= 0:
        return None
    if _write_limiter is None or _write_limiter.rate != rate / 60.0:
        _write_limiter = RateLimiter(rate_per_min=rate, burst=max(1, rate // 2))
    return _write_limiter


def _limited(limiter: Optional[RateLimiter], request: Request) -> None:
    if limiter is not None and not limiter.allow(rate_limit_key(client_ip(request))):
        raise HTTPException(status_code=429, detail="Too many requests", headers={"Retry-After": "60"})


async def _json_body(request: Request) -> dict:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise HTTPException(status_code=413, detail="Body too large")
    try:
        payload = json.loads(body or b"null")
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Body must be JSON") from None
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Body must be a JSON object")
    return payload


def _endpoint(payload: dict) -> str:
    try:
        return subscriptions.validate_endpoint(payload.get("endpoint"))
    except SubscriptionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@router.get("/config")
def push_config():
    s = get_settings()
    return {"enabled": s.push_enabled, "publicKey": s.vapid_public_key if s.push_enabled else None}


@router.post("/subscribe", status_code=204)
async def subscribe(request: Request):
    _keys()
    _limited(write_limiter(), request)
    payload = await _json_body(request)
    try:
        fields = subscriptions.validate_subscribe(payload)
    except SubscriptionError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    if subscriptions.find(fields["endpoint"]) is None and subscriptions.is_full():
        logger.warning("Push subscriptions are at the cap (%s); refusing a new one", subscriptions.MAX_SUBSCRIPTIONS)
        raise HTTPException(status_code=503, detail="Reminders are full right now")
    subscriptions.upsert(fields)
    return Response(status_code=204)


@router.post("/unsubscribe", status_code=204)
async def unsubscribe(request: Request):
    _keys()
    _limited(write_limiter(), request)
    subscriptions.delete(_endpoint(await _json_body(request)))
    return Response(status_code=204)


@router.post("/test")
async def send_test(request: Request):
    keys = _keys()
    _limited(_test_limiter, request)
    endpoint = _endpoint(await _json_body(request))
    sub = subscriptions.find(endpoint)
    if sub is None:
        raise HTTPException(status_code=404, detail="Not subscribed")
    result = send(sub["endpoint"], sub["p256dh"], sub["auth"], reminders.test_message(), keys, ttl=600)
    reminders.record_result(sub, result, None, datetime.now(timezone.utc))
    if not result.ok:
        return JSONResponse(status_code=502, content={"detail": "The push service refused the message", "status": result.status})
    return {"sent": True}


def _require_cron(request: Request) -> None:
    expected = get_settings().push_cron_token or ""
    if not expected:
        raise HTTPException(status_code=404, detail="Not Found")
    key = rate_limit_key(client_ip(request))
    if _cron_failures.blocked(key):
        raise HTTPException(status_code=429, detail="Too many attempts", headers={"Retry-After": "60"})
    scheme, _, token = (request.headers.get("authorization") or "").partition(" ")
    ok = scheme.lower() == "bearer" and hmac.compare_digest(
        hashlib.sha256(token.strip().encode("utf-8", "surrogateescape")).digest(),
        hashlib.sha256(expected.encode()).digest(),
    )
    if not ok:
        _cron_failures.allow(key)
        raise HTTPException(status_code=401, detail="Invalid token", headers={"WWW-Authenticate": "Bearer"})


@router.post("/send-due")
def send_due(request: Request):
    keys = _keys()
    _require_cron(request)
    try:
        result = reminders.send_due(keys, game_today())
    except PyMongoError:
        logger.exception("Daily push reminders: database error")
        raise HTTPException(status_code=503, detail="Database unavailable") from None
    return {"gameDate": game_today(), **result.as_dict()}


@router.get("/stats")
def push_stats(request: Request):
    """Subscriber count, for the scheduler's log. Same token as send-due."""
    _keys()
    _require_cron(request)
    return {"subscriptions": subscriptions.count()}

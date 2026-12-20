"""Push subscriptions: validating what the browser sends, and storing it.

One document per subscription in the ``push_subscriptions`` collection,
keyed by a hash of the endpoint so the endpoint (a capability URL: anyone
holding it can send to that browser) is never used as an id in logs:

    _id            sha256(endpoint), hex
    endpoint       push service URL (allow-listed hosts only)
    p256dh, auth   the subscription's encryption keys (base64url)
    tz             IANA zone of the player's device, e.g. "America/Chicago"
    hour           local hour (6-22) the reminder may go out from
    streak         {"count": int, "lastWonDate": "YYYY-MM-DD" | None}
    lastPlayed     game date of the player's last finished Daily
    lastSent       game date the last reminder was sent for
    failures       consecutive failed sends (not counting 404/410)
    createdAt, updatedAt

Nothing in it identifies a person: no account, no IP, no user agent.
"""
from __future__ import annotations

import hashlib
import re
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.db import MongoDB
from app.push.webpush import WebPushError, b64url_decode, load_public_key

COLLECTION = "push_subscriptions"

# The push services browsers use. We only ever POST to these, so a forged
# "subscription" can't turn the API into a request cannon aimed at any
# other host (SSRF).
ALLOWED_ENDPOINT_HOSTS = (
    "fcm.googleapis.com",  # Chrome, Edge on Android, Samsung Internet, Brave
    "android.googleapis.com",  # older Chrome subscriptions
    "push.services.mozilla.com",  # Firefox (updates.push.services.mozilla.com)
    "push.apple.com",  # Safari on macOS and iOS home-screen apps (web.push.apple.com)
    "notify.windows.com",  # Edge on Windows (*.notify.windows.com)
)

MAX_ENDPOINT_LENGTH = 1024
DEFAULT_HOUR = 9
MIN_HOUR = 6
MAX_HOUR = 22
# Give up on a subscription after this many failed sends in a row that
# weren't a clear "gone" (404/410), e.g. a push service that keeps 400ing.
MAX_FAILURES = 5
# New subscriptions stop being accepted past this many (about 25 MB of the
# 512 MB Atlas M0), so a script can't fill the database with fake ones.
MAX_SUBSCRIPTIONS = 50_000

_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


class SubscriptionError(ValueError):
    """The client sent something we won't store (400)."""


def collection():
    return MongoDB.get_db()[COLLECTION]


def subscription_id(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode("utf-8")).hexdigest()


def host_allowed(host: str) -> bool:
    host = host.lower().rstrip(".")
    return any(host == allowed or host.endswith("." + allowed) for allowed in ALLOWED_ENDPOINT_HOSTS)


def validate_endpoint(endpoint: Any) -> str:
    if not isinstance(endpoint, str) or not endpoint or len(endpoint) > MAX_ENDPOINT_LENGTH:
        raise SubscriptionError("endpoint must be a URL")
    parsed = urllib.parse.urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise SubscriptionError("endpoint must be an https URL")
    if parsed.port not in (None, 443):
        raise SubscriptionError("endpoint must use the default port")
    if not host_allowed(parsed.hostname):
        raise SubscriptionError("endpoint is not a known push service")
    return endpoint


def _date(value: Any, name: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or not _DATE_RE.fullmatch(value):
        raise SubscriptionError(f"{name} must be YYYY-MM-DD")
    return value


def validate_subscribe(payload: Any) -> dict:
    """Turn a POST /push/subscribe body into the fields to store.

    Body: {"subscription": PushSubscription.toJSON(), "timeZone": str,
    "hour": int, "streak": {"count", "lastWonDate"}, "lastPlayedDate": str}
    """
    if not isinstance(payload, dict):
        raise SubscriptionError("body must be a JSON object")
    sub = payload.get("subscription")
    if not isinstance(sub, dict):
        raise SubscriptionError("subscription is required")
    endpoint = validate_endpoint(sub.get("endpoint"))
    keys = sub.get("keys")
    if not isinstance(keys, dict):
        raise SubscriptionError("subscription.keys is required")
    p256dh, auth = keys.get("p256dh"), keys.get("auth")
    if not isinstance(p256dh, str) or not isinstance(auth, str) or len(p256dh) > 200 or len(auth) > 100:
        raise SubscriptionError("subscription keys are missing")
    try:
        load_public_key(b64url_decode(p256dh))
        if len(b64url_decode(auth)) != 16:
            raise SubscriptionError("subscription.keys.auth must be 16 bytes")
    except (WebPushError, ValueError, TypeError) as exc:
        if isinstance(exc, SubscriptionError):
            raise
        raise SubscriptionError("subscription keys are invalid") from None

    tz = payload.get("timeZone")
    if not isinstance(tz, str) or len(tz) > 64:
        raise SubscriptionError("timeZone must be an IANA time zone")
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise SubscriptionError("timeZone must be an IANA time zone") from None

    hour = payload.get("hour", DEFAULT_HOUR)
    if isinstance(hour, bool) or not isinstance(hour, int) or not MIN_HOUR <= hour <= MAX_HOUR:
        raise SubscriptionError(f"hour must be a whole number from {MIN_HOUR} to {MAX_HOUR}")

    streak_in = payload.get("streak") or {}
    if not isinstance(streak_in, dict):
        raise SubscriptionError("streak must be an object")
    count = streak_in.get("count", 0)
    if isinstance(count, bool) or not isinstance(count, int) or not 0 <= count <= 100_000:
        raise SubscriptionError("streak.count must be a whole number")
    streak = {"count": count, "lastWonDate": _date(streak_in.get("lastWonDate"), "streak.lastWonDate")}

    return {
        "endpoint": endpoint,
        "p256dh": p256dh,
        "auth": auth,
        "tz": tz,
        "hour": hour,
        "streak": streak,
        "lastPlayed": _date(payload.get("lastPlayedDate"), "lastPlayedDate"),
    }


def upsert(fields: dict, now: Optional[datetime] = None) -> None:
    """Store or refresh a subscription. Resubscribing (or the app sending
    an update after a game) resets the failure count but keeps lastSent,
    so it can't trigger a second reminder the same day."""
    now = now or datetime.now(timezone.utc)
    collection().update_one(
        {"_id": subscription_id(fields["endpoint"])},
        {
            "$set": {**fields, "failures": 0, "updatedAt": now},
            "$setOnInsert": {"createdAt": now, "lastSent": None},
        },
        upsert=True,
    )


def find(endpoint: str) -> Optional[dict]:
    return collection().find_one({"_id": subscription_id(endpoint)})


def delete(endpoint: str) -> bool:
    return collection().delete_one({"_id": subscription_id(endpoint)}).deleted_count > 0


def delete_by_id(sub_id: str) -> None:
    collection().delete_one({"_id": sub_id})


def count() -> int:
    return collection().count_documents({})


def is_full() -> bool:
    return collection().estimated_document_count() >= MAX_SUBSCRIPTIONS


"""The daily reminder: who is due, what it says, and sending it.

An outside scheduler (.github/workflows/push-reminders.yml) calls
POST /push/send-due about once an hour. Each call sends to every
subscription that is due right now:

- the player's local time (their device's zone) is at or past their chosen
  hour (9 AM by default) and before QUIET_FROM (10 PM), so a late or missed
  scheduler run never buzzes a phone at night;
- they haven't been reminded about today's Daily yet (``lastSent``);
- they haven't already finished today's Daily (``lastPlayed``).

"Today" is the game date (midnight GAME_TZ), the same day the Daily itself
uses. Far from US Eastern that means the reminder can arrive when the new
Daily comes out rather than at 9 AM, e.g. 2 PM in Tokyo; see
docs/push-notifications.md.
"""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Iterable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.push import subscriptions
from app.push.webpush import PushResult, VapidKeys, send

logger = logging.getLogger(__name__)

# No reminders from this local hour on (and none before the chosen hour).
QUIET_FROM = 22
SEND_WORKERS = 8
APP_PATH = "/?mode=daily&utm_source=push"

_run_lock = threading.Lock()


def previous_day(game_date: str) -> str:
    return (date.fromisoformat(game_date) - timedelta(days=1)).isoformat()


def live_streak(streak: Optional[dict], game_date: str) -> int:
    """Streak still alive going into ``game_date`` (won yesterday), else 0."""
    if not streak:
        return 0
    if streak.get("lastWonDate") == previous_day(game_date):
        return int(streak.get("count") or 0)
    return 0


def message(sub: dict, game_date: str) -> dict:
    """Notification content. The service worker (frontend/public/sw.js)
    shows title and body and opens ``url`` on tap."""
    streak = live_streak(sub.get("streak"), game_date)
    if streak >= 2:
        body = f"Keep your {streak}-day streak alive. Where did today's player go to college?"
    elif streak == 1:
        body = "You won yesterday. Make it two in a row: where did today's player go to college?"
    else:
        body = "Today's mystery player is up. Where did they go to college?"
    return {
        "title": "New WhereDid Daily",
        "body": body,
        "url": APP_PATH,
        "tag": "daily",
        "date": game_date,
    }


def test_message() -> dict:
    return {
        "title": "WhereDid reminders are on",
        "body": "This is what your daily reminder will look like.",
        "url": APP_PATH,
        "tag": "test",
    }


def local_hour(tz: str, now: datetime) -> Optional[int]:
    try:
        return now.astimezone(ZoneInfo(tz)).hour
    except (ZoneInfoNotFoundError, ValueError):
        return None


def is_due(sub: dict, game_date: str, now: datetime) -> bool:
    if sub.get("lastSent") == game_date or sub.get("lastPlayed") == game_date:
        return False
    streak = sub.get("streak") or {}
    if streak.get("lastWonDate") == game_date:
        return False  # already won today (an older client may not send lastPlayed)
    hour = local_hour(sub.get("tz", ""), now)
    if hour is None:
        return False
    start = int(sub.get("hour", subscriptions.DEFAULT_HOUR))
    return start <= hour < max(QUIET_FROM, start + 1)


@dataclass
class RunResult:
    checked: int = 0
    due: int = 0
    sent: int = 0
    removed: int = 0
    failed: int = 0
    skipped_busy: bool = False
    statuses: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "checked": self.checked,
            "due": self.due,
            "sent": self.sent,
            "removed": self.removed,
            "failed": self.failed,
            "busy": self.skipped_busy,
            "statuses": {str(k): v for k, v in sorted(self.statuses.items())},
        }


Sender = Callable[[dict, dict], PushResult]


def _default_sender(keys: VapidKeys) -> Sender:
    def _send(sub: dict, payload: dict) -> PushResult:
        return send(
            sub["endpoint"], sub["p256dh"], sub["auth"], payload, keys,
            topic="daily-reminder",
        )

    return _send


def record_result(sub: dict, result: PushResult, game_date: Optional[str], now: datetime) -> str:
    """Update the stored subscription after one send. Returns 'sent',
    'removed' or 'failed'."""
    coll = subscriptions.collection()
    if result.ok:
        update = {"$set": {"failures": 0, "lastSuccessAt": now}}
        if game_date:
            update["$set"]["lastSent"] = game_date
        coll.update_one({"_id": sub["_id"]}, update)
        return "sent"
    if result.gone or (sub.get("failures", 0) + 1) >= subscriptions.MAX_FAILURES:
        subscriptions.delete_by_id(sub["_id"])
        return "removed"
    coll.update_one({"_id": sub["_id"]}, {"$inc": {"failures": 1}, "$set": {"lastFailureAt": now}})
    return "failed"


def send_due(
    keys: VapidKeys,
    game_date: str,
    now: Optional[datetime] = None,
    sender: Optional[Sender] = None,
) -> RunResult:
    """Send today's reminder to everyone due. Safe to call often: each
    subscription gets at most one reminder per game date. A second call
    while one is running returns straight away with ``busy``."""
    now = now or datetime.now(timezone.utc)
    sender = sender or _default_sender(keys)
    result = RunResult()
    if not _run_lock.acquire(blocking=False):
        result.skipped_busy = True
        return result
    try:
        candidates: Iterable[dict] = subscriptions.collection().find(
            {"lastSent": {"$ne": game_date}, "lastPlayed": {"$ne": game_date}}
        )
        due = []
        for sub in candidates:
            result.checked += 1
            if is_due(sub, game_date, now):
                due.append(sub)
        result.due = len(due)

        def _one(sub: dict) -> tuple[str, int]:
            try:
                push = sender(sub, message(sub, game_date))
            except Exception:  # a bad stored key etc.: count it, keep going
                logger.exception("Push send failed for subscription %s", sub["_id"][:12])
                push = PushResult(0)
            return record_result(sub, push, game_date, now), push.status

        with ThreadPoolExecutor(max_workers=SEND_WORKERS, thread_name_prefix="push") as pool:
            for outcome, status in pool.map(_one, due):
                setattr(result, outcome, getattr(result, outcome) + 1)
                result.statuses[status] = result.statuses.get(status, 0) + 1
    finally:
        _run_lock.release()
    logger.info("Daily push reminders: %s", result.as_dict(), extra={"push": result.as_dict()})
    return result

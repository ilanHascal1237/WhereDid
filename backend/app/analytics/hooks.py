"""One-line hooks called from existing routes, where the server already knows
the outcome. Every hook swallows its own errors and never touches Mongo on the
hot path except for an occasional cached lookup of recent daily players.
"""
import logging
import threading
import time
from typing import Dict, Optional

from app.db import get_daily_challenges_collection
from app.observability import current_client
from .events import guess_doc
from .store import writer

logger = logging.getLogger(__name__)

TIER_FIELDS = ("tier", "fame_tier", "popularity_tier")

# player_id -> daily date, for the last few dailies. /game/guess is shared by
# Daily and Endless, so this is how a guess is attributed to a mode.
_daily_cache: Dict[str, str] = {}
_daily_cache_at = 0.0
_daily_lock = threading.Lock()
_REFRESH_AFTER_MISS = 30  # seconds; a new daily is picked at the first request of the day


def _daily_date_for(player_id: str) -> Optional[str]:
    global _daily_cache, _daily_cache_at
    hit = _daily_cache.get(player_id)
    if hit or time.time() - _daily_cache_at < _REFRESH_AFTER_MISS:
        return hit
    with _daily_lock:
        if time.time() - _daily_cache_at >= _REFRESH_AFTER_MISS:
            _daily_cache_at = time.time()
            try:
                rows = get_daily_challenges_collection().find(
                    {"kind": "daily"}, {"date": 1, "player_id": 1, "_id": 0}
                ).sort("date", -1).limit(3)
                _daily_cache = {r["player_id"]: r["date"] for r in rows if r.get("player_id")}
            except Exception:
                logger.debug("analytics: daily lookup failed", exc_info=True)
    return _daily_cache.get(player_id)


def _tier(doc: dict):
    for f in TIER_FIELDS:
        if doc.get(f) not in (None, ""):
            return doc[f]
    return None


def _enqueue(doc: dict) -> None:
    c = current_client()
    writer.enqueue(doc, client_id=c.client_id, ip=c.ip, user_agent=c.user_agent)


def record_guess(guess, is_correct: bool, player: Optional[dict]) -> None:
    """Hook for POST /game/guess (Daily and Endless)."""
    try:
        if player is None:
            return
        player_id = str(player.get("_id"))
        day = _daily_date_for(player_id)
        _enqueue(guess_doc(
            "daily" if day else "endless", is_correct,
            difficulty=getattr(guess, "difficulty", None), league=player.get("league"),
            guess_text=getattr(guess, "guessed_college", None), player_id=player_id,
            tier=_tier(player), day=day,
        ))
    except Exception:
        logger.debug("analytics: record_guess failed", exc_info=True)


def record_mascot_guess(guess, is_correct: bool, college: Optional[dict]) -> None:
    """Hook for POST /game/mascot/guess."""
    try:
        if college is None:
            return
        _enqueue(guess_doc(
            "mascot", is_correct,
            difficulty=getattr(guess, "difficulty", None),
            guess_text=getattr(guess, "guessed_college", None),
        ))
    except Exception:
        logger.debug("analytics: record_mascot_guess failed", exc_info=True)

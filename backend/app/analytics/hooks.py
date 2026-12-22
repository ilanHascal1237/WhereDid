"""One-line hooks called from existing routes, where the server already knows
the outcome. Every hook swallows its own errors and never touches Mongo on the
hot path.

The mode, date and difficulty come from the verified round token, so a guess is
logged under the round it was judged in (an Endless guess on a recent daily
player stays Endless, and the difficulty is the one the hints were shown at).
"""
import logging
from typing import Optional

from app.observability import current_client
from .events import daily_result_doc, guess_doc
from .store import writer

logger = logging.getLogger(__name__)

TIER_FIELDS = ("tier", "fame_tier", "popularity_tier")


def _tier(doc: dict):
    for f in TIER_FIELDS:
        if doc.get(f) not in (None, ""):
            return doc[f]
    return None


def _enqueue(doc: dict) -> None:
    c = current_client()
    writer.enqueue(doc, client_id=c.client_id, ip=c.ip, user_agent=c.user_agent)


def record_guess(guess, round_, is_correct: bool, player: Optional[dict]) -> None:
    """Hook for POST /game/guess (Daily and Endless). `round_` is the verified
    round the guess was judged against."""
    try:
        if player is None:
            return
        _enqueue(guess_doc(
            round_.mode, is_correct,
            difficulty=round_.difficulty, league=player.get("league"),
            guess_text=getattr(guess, "guessed_college", None), player_id=str(player.get("_id")),
            tier=_tier(player), day=round_.date if round_.mode == "daily" else None,
        ))
    except Exception:
        logger.debug("analytics: record_guess failed", exc_info=True)


def record_mascot_guess(guess, round_, is_correct: bool, college: Optional[dict]) -> None:
    """Hook for POST /game/mascot/guess."""
    try:
        if college is None:
            return
        _enqueue(guess_doc(
            "mascot", is_correct,
            difficulty=round_.difficulty,
            guess_text=getattr(guess, "guessed_college", None),
        ))
    except Exception:
        logger.debug("analytics: record_mascot_guess failed", exc_info=True)


def record_daily_result(round_, player: Optional[dict]) -> None:
    """Hook for POST /game/guess: once a Daily round is over, write its result
    (won or lost, guesses used) from the verified round. `round_` is the round
    after the guess was counted."""
    try:
        if round_.mode != "daily" or not round_.over or not round_.date:
            return
        _enqueue(daily_result_doc(
            round_.date, round_.difficulty, round_.outcome == "won", round_.guesses,
            league=(player or {}).get("league"),
        ))
    except Exception:
        logger.debug("analytics: record_daily_result failed", exc_info=True)

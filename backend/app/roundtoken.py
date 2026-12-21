"""Stateless signed round tokens.

Each round (a Daily challenge, an Endless player, a Mascot) hands the client
an opaque token holding the round's state: mode, target id, difficulty,
guesses used / allowed, the outcome so far and an expiry. Guess endpoints
take the token back, check it, count the guess and return an updated token.
The answer is only revealed for a token whose round is over (won or out of
guesses), so it can't be fetched directly from a player id.

Nothing is stored server-side: the state travels with the client and an
HMAC-SHA256 signature (keyed by ROUND_TOKEN_SECRET) stops it being edited.
That keeps the free-tier database write-free and survives restarts, as long
as the secret stays the same.

Format: ``<base64url(compact JSON)>.<base64url(HMAC-SHA256 truncated to 16 bytes)>``,
no padding; about 150 characters. See docs/round-tokens.md.

What this does not stop: a client can start a fresh round and burn its
guesses to reach the reveal. That is the same as playing the round.
"""

import base64
import hashlib
import hmac
import json
import logging
import secrets
import threading
import time
from dataclasses import dataclass, replace
from datetime import date as date_type, datetime, time as time_type, timedelta
from typing import Optional

from app.config import get_settings

logger = logging.getLogger("wheredid")

# Daily tokens stay valid this long after the game day ends, so a game
# started just before midnight can still be finished.
DAILY_GRACE = timedelta(hours=2)
# Lifetime of Endless / Mascot tokens and of Daily tokens for past dates.
ROUND_TTL = timedelta(hours=6)

# Truncated HMAC: 128 bits is plenty against forgery and keeps tokens short.
SIGNATURE_BYTES = 16
# Mixed into every signature, so a future format change can't be confused
# with this one even under the same secret.
_DOMAIN = b"wheredid-round-v1."

# Upper bound on what a client may send back; real tokens are ~150 chars.
MAX_TOKEN_LENGTH = 512

DAILY, ENDLESS, MASCOT = "daily", "endless", "mascot"
PLAYING, WON, LOST = "playing", "won", "lost"

_MODE_CODES = {DAILY: "d", ENDLESS: "e", MASCOT: "m"}
_OUTCOME_CODES = {PLAYING: "p", WON: "w", LOST: "l"}
# "standard" is the Daily. Daily tokens from before it had one difficulty carry
# easy, medium or hard and stay valid until they expire.
_DIFFICULTY_CODES = {"easy": "e", "medium": "m", "hard": "h", "standard": "s"}


def _invert(mapping: dict) -> dict:
    return {v: k for k, v in mapping.items()}


_MODES = _invert(_MODE_CODES)
_OUTCOMES = _invert(_OUTCOME_CODES)
_DIFFICULTIES = _invert(_DIFFICULTY_CODES)


class RoundTokenError(Exception):
    """A token was missing, invalid, expired or doesn't allow the action.

    `status` is the HTTP status the route should answer with.
    """

    def __init__(self, message: str, status: int = 403):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Round:
    mode: str
    target: str
    difficulty: str
    max_guesses: int
    expires: int  # unix seconds
    guesses: int = 0
    outcome: str = PLAYING
    date: Optional[str] = None  # daily only

    @property
    def over(self) -> bool:
        return self.outcome != PLAYING


# --- secret -------------------------------------------------------------

_dev_secret: Optional[bytes] = None
_dev_lock = threading.Lock()


def _key() -> bytes:
    settings = get_settings()
    if settings.round_token_secret:
        return settings.round_token_secret.encode()
    # Production can't get here: config.py requires the variable there.
    global _dev_secret
    with _dev_lock:
        if _dev_secret is None:
            _dev_secret = secrets.token_bytes(32)
            if settings.app_env != "test":
                logger.warning(
                    "ROUND_TOKEN_SECRET is not set; using a random per-process key. "
                    "Round tokens will stop working when the server restarts."
                )
        return _dev_secret


def reset_dev_secret() -> None:
    """Forget the generated development key (tests)."""
    global _dev_secret
    with _dev_lock:
        _dev_secret = None


# --- encoding -----------------------------------------------------------

def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload_b64: str) -> str:
    digest = hmac.new(_key(), _DOMAIN + payload_b64.encode("ascii"), hashlib.sha256).digest()
    return _b64encode(digest[:SIGNATURE_BYTES])


def issue(round_: Round) -> str:
    """Serialize and sign a round."""
    payload = {
        "m": _MODE_CODES[round_.mode],
        "t": round_.target,
        "f": _DIFFICULTY_CODES[round_.difficulty],
        "x": round_.max_guesses,
        "g": round_.guesses,
        "o": _OUTCOME_CODES[round_.outcome],
        "e": round_.expires,
    }
    if round_.date:
        payload["d"] = round_.date
    payload_b64 = _b64encode(json.dumps(payload, separators=(",", ":")).encode())
    return f"{payload_b64}.{_sign(payload_b64)}"


def verify(token: Optional[str], now: Optional[float] = None) -> Round:
    """Check a token's signature and expiry and return its round.

    Raises RoundTokenError on anything wrong. The messages don't say which
    check failed beyond "invalid" vs "expired".
    """
    if not token:
        raise RoundTokenError("A round token is required.")
    if len(token) > MAX_TOKEN_LENGTH or token.count(".") != 1:
        raise RoundTokenError("Invalid round token.")
    payload_b64, signature = token.split(".")
    try:
        expected = _sign(payload_b64)
    except UnicodeEncodeError:
        raise RoundTokenError("Invalid round token.") from None
    if not hmac.compare_digest(expected, signature):
        raise RoundTokenError("Invalid round token.")

    # Signed by us, so a parse failure means a bug, but fail closed anyway.
    try:
        data = json.loads(_b64decode(payload_b64))
        round_ = Round(
            mode=_MODES[data["m"]],
            target=str(data["t"]),
            difficulty=_DIFFICULTIES[data["f"]],
            max_guesses=int(data["x"]),
            guesses=int(data["g"]),
            outcome=_OUTCOMES[data["o"]],
            expires=int(data["e"]),
            date=data.get("d"),
        )
    except (ValueError, KeyError, TypeError):
        raise RoundTokenError("Invalid round token.") from None

    if (time.time() if now is None else now) >= round_.expires:
        raise RoundTokenError("This round has expired. Start a new one.")
    return round_


# --- rules --------------------------------------------------------------

def daily_expiry(day: str, now: Optional[datetime] = None) -> int:
    """End of `day` in GAME_TZ plus DAILY_GRACE, as unix seconds.

    A past date (archive play) always gets at least ROUND_TTL from now, so
    it stays playable even when its grace window is about to close.
    """
    tz = get_settings().tz
    now = now or datetime.now(tz)
    next_day = date_type.fromisoformat(day) + timedelta(days=1)
    end = datetime.combine(next_day, time_type.min, tzinfo=tz) + DAILY_GRACE
    if next_day <= now.astimezone(tz).date():
        end = max(end, now + ROUND_TTL)
    return int(end.timestamp())


def new_round(mode: str, target: str, difficulty: str, max_guesses: int,
              date: Optional[str] = None, now: Optional[datetime] = None) -> Round:
    if difficulty not in _DIFFICULTY_CODES:
        difficulty = "medium"
    if mode == DAILY:
        expires = daily_expiry(date, now)
    else:
        expires = int(((now or datetime.now(get_settings().tz)) + ROUND_TTL).timestamp())
    return Round(mode=mode, target=str(target), difficulty=difficulty,
                 max_guesses=max_guesses, expires=expires, date=date)


def check_playable(round_: Round, modes: tuple, target: str) -> None:
    """Raise unless `round_` is an unfinished round of one of `modes` for `target`."""
    if round_.mode not in modes or round_.target != str(target):
        raise RoundTokenError("This round token is for a different round.")
    if round_.over:
        raise RoundTokenError("This round is already over.", status=409)
    if round_.guesses >= round_.max_guesses:
        raise RoundTokenError("No guesses left in this round.", status=409)


def record_guess(round_: Round, correct: bool) -> Round:
    """The round after one more guess."""
    guesses = round_.guesses + 1
    if correct:
        outcome = WON
    elif guesses >= round_.max_guesses:
        outcome = LOST
    else:
        outcome = PLAYING
    return replace(round_, guesses=guesses, outcome=outcome)


def check_revealable(round_: Round, modes: tuple, target: str) -> None:
    """Raise unless `round_` is a finished round of one of `modes` for `target`."""
    if round_.mode not in modes or round_.target != str(target):
        raise RoundTokenError("This round token is for a different round.")
    if not round_.over:
        raise RoundTokenError("The answer is only revealed once the round is over.")

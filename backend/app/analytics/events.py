"""Event schema, validation and document builders.

Documents are deliberately tiny (short keys, no free text except a capped
wrong-guess string) to respect Atlas M0's 512 MB:

    t    type            "daily_start" | "daily_finish" | "endless_end" | "mascot_end" | "guess"
                         | "daily_result" (server-written when a Daily round ends)
    d    date            "YYYY-MM-DD" (the daily's date for daily events, else server date)
    m    mode            "daily" | "endless" | "mascot"
    df   difficulty      "easy" | "medium" | "hard" | "standard" (the Daily)
    lg   league          "NBA" | "NFL" | "all"
    c    client hash     16 hex chars, salted + rotated daily (see store.py)
    w    won             daily_finish and daily_result
    g    guesses used    daily_finish and daily_result
    cs   current streak  daily_finish only, optional: bucket index (STREAK_BUCKETS)
    ls   longest streak  daily_finish only, optional: bucket index (STREAK_BUCKETS)
    wr   win rate        daily_finish only, optional: bucket index (WIN_RATE_BUCKETS)
    gp   games played    daily_finish only, optional: bucket index (PLAYED_BUCKETS)
    s    score           endless_end / mascot_end
    ok   correct         guess only
    x    wrong guess     guess only, when wrong; lowercased, <= 48 chars
    p    player id       daily guesses only (for per-daily wrong guesses)
    tr   tier            guess only, if the player document has a tier
    exp  expiry          TTL field (not set here; added by the writer)
"""
import re
from datetime import date, datetime, timedelta
from typing import Any, Optional, Tuple

from app import testclock
from app.config import get_settings

CLIENT_EVENT_TYPES = {"daily_start", "daily_finish", "endless_end", "mascot_end"}
# Written by the server only, never accepted from POST /events: a
# daily_result's won and guesses come from the verified round token, so the
# solved-in-X distribution can't be faked short of really playing.
SERVER_EVENT_TYPES = {"guess", "daily_result"}
ALL_EVENT_TYPES = CLIENT_EVENT_TYPES | SERVER_EVENT_TYPES

MODE_BY_TYPE = {
    "daily_start": "daily",
    "daily_finish": "daily",
    "endless_end": "endless",
    "mascot_end": "mascot",
}
DIFFICULTIES = {"easy", "medium", "hard", "standard"}
LEAGUES = {"NBA", "NFL", "all"}

MAX_BODY_BYTES = 2048
MAX_GUESS_TEXT = 48
MAX_GUESSES = 10
MAX_SCORE = 10_000

# Self-reported Daily stats on daily_finish are sent as a bucket index, never
# the exact number: an exact streak (47 today, 48 tomorrow) would link one
# player across days, which the daily-rotating client hash exists to stop.
# Each bucket is (low, high) inclusive; None means no upper bound. The
# frontend keeps the same lists in frontend/src/services/standing.ts.
STREAK_BUCKETS = ((0, 0), (1, 1), (2, 3), (4, 7), (8, 14), (15, 30), (31, 60), (61, None))
WIN_RATE_BUCKETS = ((0, 19), (20, 39), (40, 59), (60, 79), (80, 89), (90, 100))
PLAYED_BUCKETS = ((1, 1), (2, 4), (5, 9), (10, 29), (30, 99), (100, None))
# payload key -> (stored key, buckets)
SELF_REPORTED_BUCKETS = {
    "streakBucket": ("cs", STREAK_BUCKETS),
    "longestStreakBucket": ("ls", STREAK_BUCKETS),
    "winRateBucket": ("wr", WIN_RATE_BUCKETS),
    "playedBucket": ("gp", PLAYED_BUCKETS),
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9\-]{8,64}$")
_GUESS_STRIP_RE = re.compile(r"[^a-z0-9 &().'\-]")


class EventValidationError(ValueError):
    pass


def today() -> date:
    """Server's canonical 'today': the same game day as game_today(), in
    GAME_TZ (default America/New_York) and honouring the e2e test clock."""
    override = testclock.current_override()
    if override is not None:
        return date.fromisoformat(override)
    return datetime.now(get_settings().tz).date()


def parse_date(value: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise EventValidationError("date must be YYYY-MM-DD")
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise EventValidationError("date must be a real calendar date")


def clean_guess(text: Any) -> Optional[str]:
    if not isinstance(text, str):
        return None
    s = _GUESS_STRIP_RE.sub("", " ".join(text.lower().split()))
    s = s.strip()[:MAX_GUESS_TEXT]
    return s or None


def _opt_choice(payload: dict, key: str, allowed: set) -> Optional[str]:
    v = payload.get(key)
    if v is None:
        return None
    # isinstance first: a dict or list isn't hashable, and `in set` would raise
    if not isinstance(v, str) or v not in allowed:
        raise EventValidationError(f"{key} must be one of {sorted(allowed)}")
    return v


def _req_int(payload: dict, key: str, lo: int, hi: int) -> int:
    v = payload.get(key)
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise EventValidationError(f"{key} must be an integer between {lo} and {hi}")
    return v


def _self_reported_buckets(payload: dict) -> dict:
    """The optional stat buckets on daily_finish: all four or none (older
    browsers send none). The longest streak can't be in a lower bucket than
    the current one."""
    present = [k for k in SELF_REPORTED_BUCKETS if payload.get(k) is not None]
    if not present:
        return {}
    if len(present) != len(SELF_REPORTED_BUCKETS):
        raise EventValidationError(f"send all of {sorted(SELF_REPORTED_BUCKETS)} or none")
    out = {key: _req_int(payload, name, 0, len(buckets) - 1)
           for name, (key, buckets) in SELF_REPORTED_BUCKETS.items()}
    if out["ls"] < out["cs"]:
        raise EventValidationError("longestStreakBucket can't be below streakBucket")
    return out


def validate_client_event(payload: Any, now: Optional[date] = None) -> Tuple[dict, str]:
    """Validate a client-sent event. Returns ``(doc, client_id)``; the client id
    is never stored as-is (the writer hashes it). Unknown keys are ignored."""
    if not isinstance(payload, dict):
        raise EventValidationError("event must be a JSON object")
    etype = payload.get("type")
    if not isinstance(etype, str) or etype not in CLIENT_EVENT_TYPES:
        raise EventValidationError(f"type must be one of {sorted(CLIENT_EVENT_TYPES)}")

    now = now or today()
    client_id = payload.get("cid") or ""
    if client_id and (not isinstance(client_id, str) or not _CLIENT_ID_RE.match(client_id)):
        raise EventValidationError("cid must be 8-64 letters, digits or dashes")

    doc = {"t": etype, "m": MODE_BY_TYPE[etype]}
    df = _opt_choice(payload, "difficulty", DIFFICULTIES)
    lg = _opt_choice(payload, "league", LEAGUES)
    if df:
        doc["df"] = df
    if lg:
        doc["lg"] = lg

    if etype.startswith("daily_"):
        d = parse_date(payload.get("date"))
        # the daily is keyed by the server's date; allow a little clock skew
        if not now - timedelta(days=2) <= d <= now + timedelta(days=1):
            raise EventValidationError("date is too far from today")
        doc["d"] = d.isoformat()
    else:
        doc["d"] = now.isoformat()

    if etype == "daily_finish":
        won = payload.get("won")
        if not isinstance(won, bool):
            raise EventValidationError("won must be true or false")
        doc["w"] = won
        doc["g"] = _req_int(payload, "guesses", 1, MAX_GUESSES)
        doc.update(_self_reported_buckets(payload))
    elif etype in ("endless_end", "mascot_end"):
        doc["s"] = _req_int(payload, "score", 0, MAX_SCORE)

    return doc, client_id


def guess_doc(mode: str, correct: bool, *, difficulty: Optional[str] = None, league: Optional[str] = None,
              guess_text: Optional[str] = None, player_id: Optional[str] = None,
              tier: Any = None, day: Optional[str] = None) -> dict:
    """Server-side ``guess`` event."""
    doc = {"t": "guess", "m": mode, "d": day or today().isoformat(), "ok": bool(correct)}
    if difficulty in DIFFICULTIES:
        doc["df"] = difficulty
    if league in LEAGUES:
        doc["lg"] = league
    if not correct:
        x = clean_guess(guess_text)
        if x:
            doc["x"] = x
    if player_id and mode == "daily":
        doc["p"] = str(player_id)[:24]
    if tier is not None and tier != "":
        doc["tr"] = str(tier)[:16]
    return doc


def daily_result_doc(day: str, difficulty: Optional[str], won: bool, guesses: int,
                     league: Optional[str] = None) -> dict:
    """Server-side ``daily_result`` event, written once when a Daily round
    ends (won, or out of guesses). Every field comes from the round token."""
    doc = {"t": "daily_result", "m": "daily", "d": day, "w": bool(won), "g": int(guesses)}
    if difficulty in DIFFICULTIES:
        doc["df"] = difficulty
    if league in LEAGUES:
        doc["lg"] = league
    return doc

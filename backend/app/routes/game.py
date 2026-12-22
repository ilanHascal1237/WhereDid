from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from app import roundtoken
from app.config import get_settings
from app.roundtoken import DAILY, ENDLESS, MASCOT, RoundTokenError
from app.services import (
    DAILY_DIFFICULTY, DAILY_MAX_GUESSES, GameService, MascotService, is_known_college,
    next_reset_at, public_college, public_player, validate_challenge_date,
)
from app.models import MAX_TOKEN_LENGTH, GuessResponse, GameGuess, MascotGuess
from app.ratelimit import limit_guesses
from app.analytics import hooks as analytics  # analytics
from app.analytics import aggregations, daily_stats

router = APIRouter(prefix="/game", tags=["game"])

# Route handlers are plain `def` (not `async def`) on purpose: pymongo is
# blocking, so FastAPI runs them in its threadpool and a slow or unreachable
# database can't freeze the event loop (and with it /health).

# Most recent ids kept from an `exclude` list. A long endless run only needs
# to avoid recent repeats, and this caps the size of the $nin query.
MAX_EXCLUDE_IDS = 500


def _parse_exclude(exclude: Optional[str]) -> list:
    if not exclude:
        return []
    ids = [i.strip() for i in exclude.split(",") if i.strip()]
    return ids[-MAX_EXCLUDE_IDS:]


def _reject_unknown_college(guessed: str) -> None:
    """422 for a guess that names no college we know, before it is counted.

    A typo or junk text ("zzqx") shouldn't cost a guess or a life; the round
    token is not advanced, so the player can just try again. An empty guess
    is a skip and always goes through.
    """
    if guessed.strip() and not is_known_college(guessed):
        raise HTTPException(
            status_code=422,
            detail=f"We don't know a college called '{guessed.strip()}'. "
                   "Pick one from the suggestions.",
        )


def _verified(token: Optional[str]) -> roundtoken.Round:
    try:
        return roundtoken.verify(token)
    except RoundTokenError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None


def _require(check, round_, modes, target) -> None:
    try:
        check(round_, modes, target)
    except RoundTokenError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from None


def _round_fields(round_: roundtoken.Round) -> dict:
    return {
        "roundToken": roundtoken.issue(round_),
        "outcome": round_.outcome,
        "guessesUsed": round_.guesses,
        "maxGuesses": round_.max_guesses,
    }


@router.get("/daily-challenge")
def get_daily_challenge(date: str = None):
    """Get the daily challenge for a specific date (YYYY-MM-DD) or today if no date provided.

    "Today" is the current date in GAME_TZ (default America/New_York). A
    malformed date, one before 2025-01-01, or one in the future returns 400.

    Every request for the same date returns the same player, with the same
    number of guesses and hints for everyone: `difficulty` is always
    "standard" (a `difficulty` parameter from an older client is ignored).
    The college is
    intentionally omitted so the client must guess it; `roundToken` must be
    sent with each guess.
    """
    challenge = GameService.get_daily_challenge(date)
    round_ = roundtoken.new_round(
        DAILY, str(challenge["player"]["_id"]), DAILY_DIFFICULTY, DAILY_MAX_GUESSES,
        date=challenge["date"],
    )
    return {
        "date": challenge["date"],
        "player": public_player(challenge["player"]),
        "difficulty": DAILY_DIFFICULTY,
        "maxGuesses": DAILY_MAX_GUESSES,
        "roundToken": roundtoken.issue(round_),
        "timeZone": get_settings().game_tz,
        "nextResetAt": next_reset_at(),
    }

@router.get("/daily-stats")
def get_daily_stats(date: Optional[str] = None):
    """How many people played the Daily on `date` (YYYY-MM-DD, default today)
    and what share of those who finished solved it:
    ``{"date", "players", "finished", "solved", "solvedRate"}``.

    Counts distinct anonymous players (the daily-salted hashes in `events`):
    `players` started or finished it, `finished` finished it, `solved` won
    it, at any difficulty. `solvedRate` is solved / finished as a whole
    percent (null until someone finishes), so players still mid-round don't
    pull it down. Below DAILY_STATS_MIN_PLAYERS (default 10) `players` is
    still returned but `finished`, `solved` and `solvedRate` are null, so the
    game shows the count without a rate. Browsers that block analytics aren't
    counted, so the numbers run a little low. Cached on the server for about
    a minute (browsers get no-store like every /game/ route, so a player sees
    their own finish once the cache turns over). Same date rules as
    /daily-challenge: a malformed date, one before 2025-01-01, or one in the
    future returns 400.

    `buckets` holds the self-reported stat buckets from today's finishers
    (see events.STREAK_BUCKETS and friends): ``{"reported", "currentStreak",
    "longestStreak", "winRate", "played"}``, each list a count per bucket,
    one entry per player. The browser works out "Top X%" itself, so looking
    never sends a player's stats. Null below DAILY_STATS_MIN_PLAYERS
    reporters. The numbers come from players' browsers, so they can be
    inflated; the game says so.

    `results` is how today's players did, from the server-written
    `daily_result` events (one per player, their first result), across every
    Daily player: ``{"finished", "solvedIn", "missed"}`` where
    ``solvedIn[i]`` counts players who solved it in ``i + 1`` guesses. It is
    null below DAILY_STATS_MIN_PLAYERS finishers, on its own floor, since
    players who block /events are in it. It holds counts only, never a
    college, and the game shows it only once the player has finished.
    """
    day = validate_challenge_date(date)
    stats = daily_stats.cache.get(day)
    min_players = get_settings().daily_stats_min_players
    # Its own floor, independent of the counts above (see the docstring).
    results = aggregations.public_results(stats.get("results"), min_players)
    if stats["players"] < min_players:
        # The count always shows; the rate and buckets wait, so a near-empty
        # day can't be read as one person's result.
        return {"date": day, "players": stats["players"], "finished": None, "solved": None,
                "solvedRate": None, "buckets": None, "results": results}
    buckets = daily_stats.buckets_cache.get(day)
    return {
        "date": day,
        "players": stats["players"],
        "finished": stats["finished"],
        "solved": stats["solved"],
        "solvedRate": aggregations.solved_rate(stats["finished"], stats["solved"]),
        "buckets": buckets if buckets and buckets["reported"] >= min_players else None,
        "results": results,
    }

@router.get("/endless/next")
def get_endless_player(
    league: Optional[str] = None,
    difficulty: str = "medium",
    exclude: Optional[str] = None,
):
    """Random player for endless mode.

    `league` is NBA, NFL or omitted for both. `exclude` is a comma-separated
    list of player ids already shown this run.
    """
    player = GameService.get_random_player(
        league=league,
        difficulty=difficulty,
        exclude=_parse_exclude(exclude),
    )
    # One guess per Endless round (a skip is sent as an empty guess).
    round_ = roundtoken.new_round(ENDLESS, str(player["_id"]), difficulty, max_guesses=1)
    return {
        "player": public_player(player),
        "hints": GameService.get_hints(str(player["_id"]), difficulty),
        "roundToken": roundtoken.issue(round_),
    }

@router.get("/hints/{player_id}")
def get_hints(player_id: str, difficulty: str):
    """Get hints for a player"""
    hints = GameService.get_hints(player_id, difficulty)
    return {"hints": hints}

@router.post("/guess", response_model=GuessResponse, dependencies=[Depends(limit_guesses)])
def submit_guess(guess: GameGuess):
    """Submit a guess (body: GameGuess).

    The guess is counted against the round in `round_token`, and the
    response carries the updated `roundToken`, the `outcome` and, once the
    round is won or lost, the revealed `player`. Rejected with 403 for a
    missing/invalid/expired/other-round token and 409 once the round is over.
    A guess that names no known college is rejected with 422 and not counted.
    """
    round_ = _verified(guess.round_token)
    _require(roundtoken.check_playable, round_, (DAILY, ENDLESS), guess.player_id)
    _reject_unknown_college(guess.guessed_college)

    is_correct, player = GameService.check_guess(guess.player_id, guess.guessed_college)
    analytics.record_guess(guess, round_, is_correct, player)  # analytics

    if player is None:
        raise HTTPException(status_code=404, detail="Player not found")

    round_ = roundtoken.record_guess(round_, is_correct)
    analytics.record_daily_result(round_, player)  # analytics: once a Daily round ends
    return GuessResponse(
        correct=is_correct,
        message="Correct! You got it!" if is_correct
        else f"Incorrect. '{guess.guessed_college}' is not the correct college.",
        player=public_player(player, reveal=True) if round_.over else None,
        **_round_fields(round_),
    )

@router.get("/mascot/next")
def get_mascot_round(difficulty: str = "medium", exclude: Optional[str] = None):
    """Random college mascot to identify. `exclude` is a comma-separated list
    of college ids already shown this run."""
    college, hints = MascotService.get_round(
        difficulty=difficulty,
        exclude=_parse_exclude(exclude),
    )
    round_ = roundtoken.new_round(MASCOT, str(college["_id"]), difficulty, max_guesses=1)
    return {
        "college": public_college(college),
        "hints": hints,
        "roundToken": roundtoken.issue(round_),
    }

@router.post("/mascot/guess", dependencies=[Depends(limit_guesses)])
def submit_mascot_guess(guess: MascotGuess):
    """Guess which school a mascot belongs to. Each mascot round is a single
    guess, so the answer is always revealed (a skip is an empty guess).
    `round_token` is required: 403 without a valid one, 409 once used. A
    guess that names no known college is rejected with 422 and not counted."""
    round_ = _verified(guess.round_token)
    _require(roundtoken.check_playable, round_, (MASCOT,), guess.college_id)
    _reject_unknown_college(guess.guessed_college)

    # Judge by the clues actually shown (the token's difficulty, not the body's)
    is_correct, college = MascotService.check_guess(
        guess.college_id, guess.guessed_college, round_.difficulty
    )
    analytics.record_mascot_guess(guess, round_, is_correct, college)  # analytics
    if college is None:
        raise HTTPException(status_code=404, detail="College not found")

    round_ = roundtoken.record_guess(round_, is_correct)
    return {
        "correct": is_correct,
        "college": public_college(college, reveal=round_.over),
        **_round_fields(round_),
    }

@router.get("/reveal/{player_id}")
def reveal_answer(
    player_id: str,
    round_token: Optional[str] = Query(None, max_length=MAX_TOKEN_LENGTH),
):
    """Reveal a player's college once the round is over.

    Requires the `round_token` of a Daily or Endless round for this player
    whose outcome is won or lost; anything else is a 403. The final guess
    response already includes the answer, so this is only a fallback.
    """
    round_ = _verified(round_token)
    _require(roundtoken.check_revealable, round_, (DAILY, ENDLESS), player_id)
    player = GameService.get_player(player_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    return public_player(player, reveal=True)

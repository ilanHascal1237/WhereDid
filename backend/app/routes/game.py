from dataclasses import replace
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from app import roundtoken
from app.config import get_settings
from app.roundtoken import DAILY, ENDLESS, MASCOT, RoundTokenError
from app.services import (
    GameService, MascotService, difficulty_rules, next_reset_at, public_college, public_player,
)
from app.models import MAX_TOKEN_LENGTH, GuessResponse, GameGuess, MascotGuess
from app.ratelimit import limit_guesses
from app.analytics import hooks as analytics  # analytics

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
def get_daily_challenge(
    date: str = None,
    difficulty: str = "medium",
    used: int = Query(0, ge=0, le=10),
):
    """Get the daily challenge for a specific date (YYYY-MM-DD) or today if no date provided.

    "Today" is the current date in GAME_TZ (default America/New_York). A
    malformed date, one before 2025-01-01, or one in the future returns 400.

    Every request for the same date returns the same player. The college is
    intentionally omitted so the client must guess it; `roundToken` must be
    sent with each guess. `used` starts the token with that many guesses
    already spent, for a game begun before tokens existed (it can only
    shorten the round, so trusting it gives nothing away).
    """
    challenge = GameService.get_daily_challenge(date)
    difficulty = difficulty if difficulty in ("easy", "medium", "hard") else "medium"
    max_guesses = difficulty_rules(difficulty)["max_guesses"]
    round_ = roundtoken.new_round(
        DAILY, str(challenge["player"]["_id"]), difficulty, max_guesses, date=challenge["date"]
    )
    if used:
        round_ = replace(round_, guesses=min(used, max_guesses - 1))
    return {
        "date": challenge["date"],
        "player": public_player(challenge["player"]),
        "difficulty": difficulty,
        "maxGuesses": max_guesses,
        "roundToken": roundtoken.issue(round_),
        "timeZone": get_settings().game_tz,
        "nextResetAt": next_reset_at(),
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

    With `round_token`, the guess is counted against that round and the
    response carries the updated `roundToken`, the `outcome` and, once the
    round is won or lost, the revealed `player`. Rejected with 403 for an
    invalid/expired/other-round token and 409 once the round is over.

    Without a token (older frontends, accepted for one release) nothing is
    counted and the answer is only returned on a correct guess.
    """
    round_ = None
    if guess.round_token:
        round_ = _verified(guess.round_token)
        _require(roundtoken.check_playable, round_, (DAILY, ENDLESS), guess.player_id)

    is_correct, player = GameService.check_guess(guess.player_id, guess.guessed_college)
    analytics.record_guess(guess, is_correct, player)  # analytics

    if player is None:
        raise HTTPException(status_code=404, detail="Player not found")

    if round_ is not None:
        round_ = roundtoken.record_guess(round_, is_correct)
        return GuessResponse(
            correct=is_correct,
            message="Correct! You got it!" if is_correct
            else f"Incorrect. '{guess.guessed_college}' is not the correct college.",
            player=public_player(player, reveal=True) if round_.over else None,
            **_round_fields(round_),
        )

    if is_correct:
        return GuessResponse(
            correct=True,
            message="Correct! You got it!",
            player=public_player(player, reveal=True)
        )
    return GuessResponse(
        correct=False,
        message=f"Incorrect. '{guess.guessed_college}' is not the correct college."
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
    guess, so with a `round_token` the answer is always revealed (a skip is
    an empty guess). Without one (older frontends, for one release) the
    school is only returned on a correct guess."""
    round_ = None
    difficulty = guess.difficulty
    if guess.round_token:
        round_ = _verified(guess.round_token)
        _require(roundtoken.check_playable, round_, (MASCOT,), guess.college_id)
        difficulty = round_.difficulty  # judge by the clues actually shown

    is_correct, college = MascotService.check_guess(
        guess.college_id, guess.guessed_college, difficulty
    )
    analytics.record_mascot_guess(guess, is_correct, college)  # analytics
    if college is None:
        raise HTTPException(status_code=404, detail="College not found")

    if round_ is None:
        return {"correct": is_correct, "college": public_college(college, reveal=is_correct)}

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

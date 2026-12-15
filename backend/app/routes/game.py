from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from app.services import GameService, MascotService, difficulty_rules, public_college, public_player
from app.models import GuessResponse, GameGuess, MascotGuess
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

@router.get("/daily-challenge")
def get_daily_challenge(date: str = None, difficulty: str = "medium"):
    """Get the daily challenge for a specific date (YYYY-MM-DD) or today if no date provided.

    "Today" is the current date in GAME_TZ (default America/New_York). A
    malformed date, one before 2025-01-01, or one in the future returns 400.

    Every request for the same date returns the same player. The college is
    intentionally omitted so the client must guess it.
    """
    challenge = GameService.get_daily_challenge(date)
    rules = difficulty_rules(difficulty)
    return {
        "date": challenge["date"],
        "player": public_player(challenge["player"]),
        "difficulty": difficulty if difficulty in ("easy", "medium", "hard") else "medium",
        "maxGuesses": rules["max_guesses"],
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
    return {
        "player": public_player(player),
        "hints": GameService.get_hints(str(player["_id"]), difficulty),
    }

@router.get("/hints/{player_id}")
def get_hints(player_id: str, difficulty: str):
    """Get hints for a player"""
    hints = GameService.get_hints(player_id, difficulty)
    return {"hints": hints}

@router.post("/guess", response_model=GuessResponse, dependencies=[Depends(limit_guesses)])
def submit_guess(guess: GameGuess):
    """Submit a guess (body: GameGuess). The client should send the guessed_college."""
    is_correct, player = GameService.check_guess(guess.player_id, guess.guessed_college)
    analytics.record_guess(guess, is_correct, player)  # analytics

    if player is None:
        raise HTTPException(status_code=404, detail="Player not found")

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
    return {"college": public_college(college), "hints": hints}

@router.post("/mascot/guess", dependencies=[Depends(limit_guesses)])
def submit_mascot_guess(guess: MascotGuess):
    """Guess which school a mascot belongs to. Always reveals the answer,
    since each mascot round is a single guess."""
    is_correct, college = MascotService.check_guess(
        guess.college_id, guess.guessed_college, guess.difficulty
    )
    analytics.record_mascot_guess(guess, is_correct, college)  # analytics
    if college is None:
        raise HTTPException(status_code=404, detail="College not found")
    return {"correct": is_correct, "college": public_college(college, reveal=True)}

@router.get("/reveal/{player_id}")
def reveal_answer(player_id: str):
    """Reveal a player's college once the round is over (out of guesses or skipped)."""
    player = GameService.get_player(player_id)
    if not player:
        raise HTTPException(status_code=404, detail="Player not found")
    return public_player(player, reveal=True)

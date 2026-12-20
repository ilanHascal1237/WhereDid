from pydantic import BaseModel, Field
from typing import Optional

from app.roundtoken import MAX_TOKEN_LENGTH

# Upper bounds on client-supplied strings. Generous for real input (the
# longest college name is well under 100 characters; ids are 24-char
# ObjectIds or short ESPN ids) but stop oversized bodies from being
# normalized, regex-matched or echoed back. Exceeding them returns 422.
MAX_ID_LENGTH = 64
MAX_GUESS_LENGTH = 100
MAX_DIFFICULTY_LENGTH = 16
# Round tokens (MAX_TOKEN_LENGTH) are capped in app/roundtoken.py.


class GameGuess(BaseModel):
    player_id: str = Field(max_length=MAX_ID_LENGTH)
    guessed_college: str = Field(max_length=MAX_GUESS_LENGTH)
    difficulty: str = Field(max_length=MAX_DIFFICULTY_LENGTH)
    # Token from the round's start (or the previous guess). Required: a
    # missing or empty one is rejected with 403 by roundtoken.verify, the
    # same as an invalid token (and as /game/reveal without one).
    round_token: Optional[str] = Field(default=None, max_length=MAX_TOKEN_LENGTH)

class MascotGuess(BaseModel):
    college_id: str = Field(max_length=MAX_ID_LENGTH)
    guessed_college: str = Field(max_length=MAX_GUESS_LENGTH)
    difficulty: str = Field(max_length=MAX_DIFFICULTY_LENGTH)
    # Required, like GameGuess.round_token
    round_token: Optional[str] = Field(default=None, max_length=MAX_TOKEN_LENGTH)

class GuessResponse(BaseModel):
    correct: bool
    message: str
    # Return a plain dict for the player payload so routes can control casing and fields.
    player: Optional[dict] = None
    roundToken: str  # updated token; send it with the next guess
    outcome: str  # "playing", "won" or "lost"
    guessesUsed: int
    maxGuesses: int

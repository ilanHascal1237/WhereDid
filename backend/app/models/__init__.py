from pydantic import BaseModel, Field
from typing import Optional

# Upper bounds on client-supplied strings. Generous for real input (the
# longest college name is well under 100 characters; ids are 24-char
# ObjectIds or short ESPN ids) but stop oversized bodies from being
# normalized, regex-matched or echoed back. Exceeding them returns 422.
MAX_ID_LENGTH = 64
MAX_GUESS_LENGTH = 100
MAX_DIFFICULTY_LENGTH = 16
# Real round tokens are ~150 characters (see app/roundtoken.py)
MAX_TOKEN_LENGTH = 512


class GameGuess(BaseModel):
    player_id: str = Field(max_length=MAX_ID_LENGTH)
    guessed_college: str = Field(max_length=MAX_GUESS_LENGTH)
    difficulty: str = Field(max_length=MAX_DIFFICULTY_LENGTH)
    # Token from the round's start (or the previous guess). Optional for one
    # release so a cached older frontend keeps working; without it the
    # answer is only returned on a correct guess.
    round_token: Optional[str] = Field(default=None, max_length=MAX_TOKEN_LENGTH)

class MascotGuess(BaseModel):
    college_id: str = Field(max_length=MAX_ID_LENGTH)
    guessed_college: str = Field(max_length=MAX_GUESS_LENGTH)
    difficulty: str = Field(max_length=MAX_DIFFICULTY_LENGTH)
    round_token: Optional[str] = Field(default=None, max_length=MAX_TOKEN_LENGTH)

class GuessResponse(BaseModel):
    correct: bool
    message: str
    # Return a plain dict for the player payload so routes can control casing and fields.
    player: Optional[dict] = None
    # Set when the guess carried a round token:
    roundToken: Optional[str] = None  # updated token; send it with the next guess
    outcome: Optional[str] = None  # "playing", "won" or "lost"
    guessesUsed: Optional[int] = None
    maxGuesses: Optional[int] = None

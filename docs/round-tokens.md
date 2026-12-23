# Round tokens

The API never sends a round's answer until that round is over. Before this,
`GET /game/reveal/{player_id}` returned the college for any id. Anyone could
take `player.id` from `/game/daily-challenge` and read today's answer.

## How it works

Rounds are tracked without accounts or database writes. Each round start
returns an opaque `roundToken`. The client sends it back with every guess,
and the server returns an updated token with each answer.

| Endpoint | Token |
| --- | --- |
| `GET /game/daily-challenge` | issues one (mode daily, 4 guesses, difficulty `standard`). Tokens from before the Daily had one difficulty carry `easy`, `medium` or `hard` and their own guess count, and stay valid until they expire |
| `GET /game/endless/next` | issues one (mode endless, 1 guess) |
| `GET /game/mascot/next` | issues one (mode mascot, 1 guess) |
| `POST /game/guess`, `POST /game/mascot/guess` | body field `round_token`; response `roundToken`, `outcome`, `guessesUsed`, `maxGuesses`, and the answer once `outcome` is `won` or `lost`. A guess that names no known college gets a 422 and no new token, so it costs nothing |
| `GET /game/reveal/{player_id}?round_token=…` | 403 unless the token is for that player and its outcome is `won` or `lost` |

A token is `base64url(compact JSON) + "." + base64url(HMAC-SHA256)`. The HMAC
is truncated to 16 bytes and there is no padding. A Daily token is about 150
characters. The payload holds the mode, target id, date (Daily only),
difficulty, max guesses, guesses used, outcome (playing/won/lost) and an
expiry. The payload is signed, not encrypted, and it never contains the answer.

Every guess must carry a token. The server checks the signature, the expiry,
the mode and the target. It also checks that the round is still playing and has
guesses left. A missing, bad, expired or wrong-round token gets a 403. A guess on a finished or exhausted round gets a 409.

- **Expiry:** a Daily token lasts until the end of its game day in `GAME_TZ`,
  plus 2 hours of grace. Endless and Mascot tokens last 6 hours. So does a
  Daily token for an archive date whose window has already closed.
- **Skips:** in Endless and Mascot, a skip is sent as an empty guess. It uses
  the round's single guess and reveals the answer.
- **Resume:** the Daily token is saved with the game in localStorage, so a
  reload mid-game keeps working. An unfinished game saved before tokens
  existed can't be continued, so it gets a fresh board for the day (the same
  as opening the game in another browser). A finished one still shows its
  result.

## Secret

`ROUND_TOKEN_SECRET` must be at least 32 characters (`openssl rand -hex 32`).
Production requires it, and startup fails with a config error without it. In
development and tests a random key is generated per process, and development
logs a warning. Keep the secret stable: changing it, or restarting a dev server
without one, invalidates in-flight rounds. Rotating the secret only interrupts
games in progress.

## What this does not stop

A player can start a fresh round (or reuse an earlier token) and burn
guesses until the answer is revealed. That is the same as playing a round,
so it is accepted. The token only guarantees that the answer can't be
fetched directly. The per-IP guess rate limit still caps brute-forcing. The
Daily result and streak live in the browser, so a player who replays from
another browser isn't detected either.

`/game/hints/{player_id}?difficulty=` is not token-gated. `standard`
(the Daily) and `easy` return three hints, `medium` two and `hard` one. They
are the colors, conference and mascot. When some of those are missing, spelling
hints fill in: the first letter, the word and letter counts, then the last
letter. The college itself is never sent.

## Removed compatibility paths

The token-aware frontend went live on 2026-12-15. On 2026-12-16 the two
paths kept for older frontends were removed: guesses without a token (now a
403) and the `used` param on `/game/daily-challenge` (now ignored, so every
Daily token starts with 0 guesses used). Together they let a script get the
Daily answer in two requests.

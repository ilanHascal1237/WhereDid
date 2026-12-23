# Sequence Diagrams

## Daily challenge: load + correct guess

`GamePage` always fetches the challenge on mount. If a game is saved under the browser's local date it is shown straight away and the fetch runs quietly; the server's `date` then decides which saved game (if any) applies.

```mermaid
sequenceDiagram
    actor U as User
    participant FE as GamePage (React)
    participant API as FastAPI /game
    participant Svc as GameService
    participant DB as MongoDB

    U->>FE: open Daily mode
    FE->>FE: read wheredid:daily:{local date} from localStorage
    opt saved game found
        FE-->>U: show saved board while loading
    end

    FE->>API: GET /game/daily-challenge
    API->>Svc: get_daily_challenge(date)
    Svc->>DB: find daily_challenges {kind: "daily", date}
    alt already picked for this date
        DB-->>Svc: player_id
        Svc->>DB: find player by id
    else first request of the day
        Svc->>DB: daily player ids from the last 120 days
        Svc->>Svc: _pick_daily_player: sha256(date) seeds league + RNG,<br/>popularity-weighted pick from the star tier,<br/>skipping recent dailies
        Svc->>DB: upsert {kind, date} with $setOnInsert player_id
        Note over Svc,DB: a request that loses the race<br/>uses the stored pick
    end
    DB-->>Svc: player document
    Svc-->>API: {date, player}
    API-->>FE: 200 {date, player (no college), difficulty, maxGuesses,<br/>roundToken, timeZone, nextResetAt}

    alt server date already has a game with a guess or a result
        FE->>FE: resume that saved game (with its round token)<br/>(an unfinished save without one gets a fresh board)
    else fresh board
        FE->>API: GET /game/hints/{playerId}?difficulty=standard
        API->>Svc: get_hints(playerId, difficulty)
        Svc->>DB: find player
        DB-->>Svc: college_colors / conference / mascot
        Svc-->>API: hints[]
        API-->>FE: 200 {hints}
        FE-)API: POST /events {type: daily_start} (fire and forget)
    end

    FE->>API: GET /game/daily-stats (no date: the server's today)
    API->>DB: distinct players, finishers and winners in events<br/>(cached 60 s per date)
    API-->>FE: 200 {date, players, finished, solved, solvedRate, buckets, results}<br/>(no rate until someone finishes)
    FE-->>U: render PlayerCard + "Show hint" button,<br/>"N players today" if date matches the board<br/>(no solve rate until this board is finished)
    U->>FE: click "Show hint" (optional, one hint per click)
    FE->>FE: hintsRevealed++ (saved with the game)

    U->>FE: submit guess "Duke"
    FE->>API: POST /game/guess {player_id, guessed_college, difficulty, round_token}
    API->>API: verify round token (HMAC, expiry, player, not over)
    API->>API: is it a college we know? (cached list)<br/>if not: 422, and the guess isn't counted
    API->>Svc: check_guess(player_id, guess)
    Svc->>DB: find player (college + aliases)
    DB-->>Svc: player
    Svc->>Svc: normalize + compare against accepted forms
    Svc-->>API: (correct, player)
    API->>API: record guess for analytics, update token<br/>(round over: also record daily_result)
    API-->>FE: 200 {correct: true, roundToken, outcome: "won",<br/>guessesUsed, maxGuesses, player (college + logo)}
    FE->>FE: save GameState, dailyResults + streak to localStorage
    FE-)API: POST /events {type: daily_finish, won, guesses,<br/>streak and win-rate buckets} (fire and forget)
    FE->>API: GET /game/daily-stats (again, now the game is over)
    API-->>FE: 200 {date, players, solved, ..., results}
    FE-->>U: result ticket + college logo + player count +<br/>"How everyone did today" + countdown
```

Notes:

- The response only includes `player` (with the college) once the round is over, won or lost. A wrong guess that leaves guesses remaining returns `outcome: "playing"` and the updated token.
- If a finished game has no answer (a reload before the final response arrived), `GET /game/reveal/{id}?round_token=...` fetches it; it only works for a finished round's token.
- `daily_start` and `daily_finish` are sent at most once per date (tracked in `localStorage`).
- `GET /game/daily-stats` is fetched when the day loads and again when the game ends. The server caches each date's count for 60 s, so a player's own finish shows up once that cache turns over. The line is decorative: it's hidden when the request fails, before anyone has played, or when the server's date differs from the board's. The count shows from the first player. While the board is being played it shows only the count; the solve rate (solved ÷ finished, so players mid-round don't pull it down) appears once the board is finished, on the Daily screen. The ticket also shows "How everyone did today" from `results`, against everyone who finished today's Daily: a headline and a smaller line that depend on the result ("You beat 54% of players", "Everyone solved it today", "You're not the only one" or "You're the first to finish"; the full list is in [design-system.md](design-system.md)), then a bar per guess count plus Missed. The first player to finish gets no bars. The cached counts can miss a result that just came in, so the browser adds the player's own when the count at that result hasn't gone up since they were playing (or, on a board already finished when the page loaded, when nobody is counted at it). It's left out when the request fails.

## Endless / Mascot: one round of the streak loop

`StreakGame` is mode-agnostic; `EndlessPage` wires it to `/game/endless/next` + `/game/guess`, `MascotPage` wires it to `/game/mascot/next` + `/game/mascot/guess`. The diagram follows Endless.

```mermaid
sequenceDiagram
    actor U as User
    participant SG as StreakGame (React)
    participant Page as EndlessPage / MascotPage
    participant API as FastAPI /game
    participant Svc as GameService / MascotService
    participant DB as MongoDB

    U->>SG: click "Start"
    SG->>Page: fetchRound(seenIds = [])
    Page->>API: GET /game/endless/next?league&difficulty&exclude
    API->>Svc: get_random_player(league, difficulty, exclude)
    Svc->>DB: popularity.sample_player: players in the difficulty's tiers<br/>(cached for 5 min)
    Svc->>Svc: popularity-weighted pick, skipping seen ids
    Note over Svc,DB: $match + $sample(1) only if no players<br/>have been scored yet
    Svc->>DB: find chosen player
    DB-->>Svc: player
    Svc-->>API: player
    API->>Svc: get_hints(player_id, difficulty)
    Svc-->>API: hints[]
    API-->>Page: 200 {player, hints, roundToken}
    Page-->>SG: {id, prompt, hints, token}
    SG-->>U: render round (phase = playing)

    opt Endless only
        U->>SG: click "Show hint" (one hint per click)
    end

    U->>SG: submit guess (or Skip, sent as an empty guess)
    SG->>Page: checkGuess(round, guess)
    Page->>API: POST /game/guess {..., round_token} (or /game/mascot/guess)
    API->>API: verify round token, then 422 if the guess<br/>names no known college (an empty guess is a skip)
    API->>Svc: check_guess(...)
    Svc->>DB: find player / grouped college, compare normalized forms
    DB-->>Svc: match result
    Svc-->>API: (correct, revealed entity)
    API-->>Page: {correct, player/college (revealed), roundToken, outcome}
    Page-->>SG: {correct, answer, logo}
    SG->>SG: update score, lives-- if wrong or skipped
    alt new best score
        SG->>SG: save best to localStorage
    end
    SG-->>U: show feedback panel (phase = feedback)

    U->>SG: click "Next" (or "See results")
    alt lives remaining
        SG->>Page: fetchRound(seenIds), which already includes this round
        Note over SG,Page: repeats the fetch-round steps above
    else lives exhausted
        SG-->>U: Game over screen (phase = over)
    end
```

Notes:

- Each Endless or Mascot round token allows one guess, so the answer is always revealed with the guess response.
- When the last life is lost, `StreakGame` sends `endless_end` or `mascot_end` to `POST /events` (fire and forget).
- Mascot rounds pick a random college from an in-process cache of colleges grouped from `players` (cleared after each sync), not from the popularity tiers.

## ESPN roster sync (background thread)

The FastAPI lifespan in `main.py` connects the Mongo client and starts a daemon thread running `espn.sync_loop`, so the API serves requests immediately.

```mermaid
sequenceDiagram
    participant Main as main.py (lifespan)
    participant Thread as sync_loop thread
    participant DB as MongoDB (players)
    participant ESPN as ESPN Site API

    Main->>DB: connect_db() (lazy client, never blocks)
    Main->>Thread: start espn.sync_loop (daemon)
    Note over Main: API serves requests immediately,<br/>not blocked on indexes or sync

    loop every SYNC_CHECK_INTERVAL_HOURS (default 6 h), 5 min after a failure
        Thread->>DB: ensure_indexes_once() (retried until it succeeds)
        Thread->>DB: needs_sync()? (newest ESPN players.updated_at)
        DB-->>Thread: stale / missing, or fresh

        alt stale or missing (older than 7 days or empty)
            Thread->>ESPN: GET teams (NBA, NFL)
            ESPN-->>Thread: team ids

            par per team (16-worker thread pool)
                Thread->>ESPN: GET /teams/{id}/roster
                ESPN-->>Thread: athletes[]
                Thread->>ESPN: GET team depth chart
                ESPN-->>Thread: depth ranks (stored ranks reused if this fails)
            end

            Thread->>Thread: keep athletes with a college on record

            par per distinct college (same pool)
                Thread->>ESPN: GET college-football / college-basketball team
                ESPN-->>Thread: colors, conference, display name
            end

            Thread->>Thread: build player documents + popularity score and tier<br/>(depth rank, salary, experience, position, curated stars)
            Thread->>DB: ensure_indexes() (unique espn_id before upserting)
            Thread->>DB: bulk upsert by espn_id (active: true, last_sync_id)
            alt sync complete (all teams and rosters loaded, at least 80% of previous count)
                Thread->>DB: mark players missing from this sync active: false
            else partial sync
                Thread->>Thread: keep missing players active
            end
            Thread->>DB: delete_many(source != "espn")
            Note over DB: drops the hand-seeded sample players
            Thread->>Thread: clear college + candidate caches
        else fresh data already present
            Thread->>Thread: skip sync
        end
    end
```

Notes:

- Indexes (`ensure_indexes` in [backend/app/db/\_\_init\_\_.py](../backend/app/db/__init__.py)): `players` on `espn_id` (unique, sparse), `league + experience`, `college_espn_id`, `college_mascot`, `source + updated_at`, and `daily_challenges` on `kind + date` (unique). The analytics writer adds its own on `events` (a TTL index on `exp`, and `d + t`), and the trace writer on `traces` (a TTL index on `exp`, and `start`).
- With `AUTO_SYNC=false` (local dev, tests, e2e), the thread only ensures the indexes, then exits. No ESPN sync runs.
- Inactive players are kept, not deleted, so past daily challenges still resolve, but they are never picked again.
- A sync lock means only one sync runs at a time; a second request while one runs is skipped.

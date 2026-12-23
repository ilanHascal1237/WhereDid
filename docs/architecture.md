# Architecture

## System overview

React talks to FastAPI over REST; FastAPI is the only thing that talks to MongoDB. Player data itself originates from ESPN's public site API and is pulled in by a background sync job, not supplied by the user. In production the static React build is served by Cloudflare Pages, the API runs as one Docker container on Render (whose edge is Cloudflare), and the data lives in MongoDB Atlas (see [hosting.md](hosting.md)).

```mermaid
flowchart TB
    subgraph Browser["Browser (served by Cloudflare Pages)"]
        UI["React app (Vite)<br/>GamePage / EndlessPage / MascotPage<br/>AdminPage at #admin"]
        LS[("localStorage<br/>daily game state incl. round token,<br/>dailyResults, streak, best scores,<br/>settings, client id")]
        UI <--> LS
    end

    subgraph Backend["FastAPI backend (Render, one uvicorn worker)"]
        MW["Middleware<br/>security headers, CORS,<br/>body-size limit, per-client rate limits,<br/>request metrics + traces,<br/>test game date (e2e only)"]
        Routes["Routes<br/>/game/*, /players/*, /events,<br/>/admin/* (bearer token), /health, /ready"]
        Services["Services<br/>GameService, MascotService,<br/>popularity (tiers + weighted picks)"]
        Tokens["roundtoken.py<br/>HMAC-signed round state"]
        Analytics["analytics<br/>queued event writer (thread),<br/>Daily player counts (cached 60 s)"]
        Obs["observability<br/>in-memory ring buffers,<br/>saved traces (thread),<br/>optional OTLP export"]
        Sync["espn.py sync_loop (thread)<br/>indexes, then sync if stale<br/>(checked every 6 h)"]
        MW --> Routes
        Routes --> Services
        Routes --> Tokens
        Routes --> Analytics
    end

    subgraph Mongo["MongoDB Atlas"]
        Players[("players")]
        Challenges[("daily_challenges")]
        Events[("events (TTL)")]
        Meta[("analytics_meta")]
        Traces[("traces (TTL)")]
    end

    ESPN["ESPN Site API<br/>site.api.espn.com"]
    OTLP["OTLP collector<br/>(optional)"]

    UI -- "HTTPS / JSON (axios, fetch for /events)" --> MW
    Services --> Players
    Routes -- "players lookups,<br/>admin report reads" --> Players
    Services --> Challenges
    Analytics -- "batched inserts,<br/>Daily player counts" --> Events
    Analytics --> Meta
    Obs -- "error, slow, job traces" --> Traces
    Obs -.-> OTLP
    Sync -- "fetch rosters, depth charts,<br/>college info" --> ESPN
    Sync -- "bulk upsert by espn_id,<br/>mark missing players inactive" --> Players
```

Notes:

- Configuration comes from environment variables, parsed and validated in [backend/app/config.py](../backend/app/config.py). See [hosting.md](hosting.md#environment-variables) for the list.
- `GET /health` is liveness only; `GET /ready` checks Mongo and that player data exists. The game also reads `gameDate` from `/ready` (at most once per game day for each page load, and only when Daily hasn't already given it today's date and there's a streak to check) so the stats dialog can judge the streak from any mode ([frontend/src/services/serverDate.ts](../frontend/src/services/serverDate.ts)). Indexes are created by `ensure_indexes_once()` in [backend/app/db/\_\_init\_\_.py](../backend/app/db/__init__.py), called at the start of each pass of the background sync loop (retried until it succeeds), so startup never blocks on Mongo.
- The daily puzzle date is "today" in `GAME_TZ` (default America/New_York), not the server's clock. For end-to-end tests only, `ALLOW_TEST_GAME_DATE=true` lets a request set it with an `X-Test-Game-Date` header ([backend/app/testclock.py](../backend/app/testclock.py)); the API refuses to start with it in production or on Render or Railway. See [testing.md](testing.md#moving-the-apis-game-date-test-only).
- Rate limits are in memory and per process, which assumes a single instance. Every route except `/health` gets a per-client limit (`RATE_LIMIT_PER_MINUTE`, default 300), and the heavy routes (daily challenge, daily stats, endless/mascot next, player search, colleges, `/ready`) a tighter one (`HEAVY_RATE_LIMIT_PER_MINUTE`, default 60), in [backend/app/security.py](../backend/app/security.py). `POST /game/guess` and `POST /game/mascot/guess` also have their own limit (`GUESS_RATE_LIMIT_PER_MINUTE`, default 30) in [backend/app/ratelimit.py](../backend/app/ratelimit.py), `POST /events` has its own limit, and repeated failed admin logins are locked out. Clients are keyed by IPv4 address or IPv6 /64.
- Each round (Daily, Endless, Mascot) hands the client an HMAC-signed round token holding the round's state; guesses send it back and the answer is only revealed once the round is over. Nothing is stored server-side. See [round-tokens.md](round-tokens.md).
- The frontend never talks to ESPN or Mongo directly; all of that is hidden behind the FastAPI routes.
- `localStorage` is a client-side convenience: it resumes today's game (including its round token and revealed hints), keeps finished results (`wheredid:dailyResults`), streak, best scores and settings, and an anonymous client id (`wheredid:cid`) sent with analytics. It is not a source of truth for game data, which always comes from the backend.
- Analytics: the guess routes record per-guess events server-side, and the browser sends a few outcome events (`daily_start`, `daily_finish`, `endless_end`, `mascot_end`) to `POST /events`. Events are queued in memory and batch-inserted by a thread into `events`, which expires them with a TTL index; `analytics_meta` holds the hashing salt. The same events feed the public "players today" count: `GET /game/daily-stats` counts the distinct anonymous players who started or finished a Daily, and how many won it, cached for 60 s per date ([backend/app/analytics/daily_stats.py](../backend/app/analytics/daily_stats.py)). Since Phase 2 of the player comparison, `daily_finish` can also carry four bucket indexes (current and longest streak, win rate, games played; never the exact numbers, see `STREAK_BUCKETS` and friends in [backend/app/analytics/events.py](../backend/app/analytics/events.py)), and the same response has a `buckets` field: how many of the day's finishers reported each bucket, one entry per anonymous id (its first finish), null below `DAILY_STATS_MIN_PLAYERS` (default 1) reporters, cached in its own 60 s cache. The Stats tab works out "Top X%" from it in the browser ([frontend/src/services/standing.ts](../frontend/src/services/standing.ts)), so looking never sends a player's stats. When a Daily round ends in `POST /game/guess`, the server also writes a `daily_result` event (won and guesses used, from the round token); the same response's `results` counts those, first result per player, as one solved-in-X distribution across all of the day's Daily players, and the result ticket shows a headline such as "You beat N% of players" with a bar per guess count (no bars for the first finisher). The browser works out the player's standing from the counts, so their own result is never sent for it. Observability (metrics, logs, traces) lives in in-memory ring buffers shown on the admin page; error, slow and background-job traces are also batch-inserted into `traces` (TTL 14 days) so they survive restarts. See [observability.md](observability.md).

## Backend module layering

```mermaid
flowchart LR
    main["backend/main.py<br/>app, middleware, /health, /ready,<br/>lifespan starts sync thread"]

    subgraph routes["app/routes"]
        game_r["game.py<br/>/game/daily-challenge<br/>/game/daily-stats<br/>/game/hints/{id}<br/>/game/guess<br/>/game/endless/next<br/>/game/mascot/next<br/>/game/mascot/guess<br/>/game/reveal/{id}"]
        players_r["players.py<br/>/players/search<br/>/players/colleges<br/>/players/{id}"]
        events_r["events.py<br/>POST /events"]
        admin_r["admin.py<br/>/admin/overview, metrics,<br/>logs, traces, traces/{id},<br/>analytics"]
    end

    subgraph core["app (top level)"]
        config["config.py<br/>settings from env"]
        security["security.py<br/>headers, body limit,<br/>per-client rate limits"]
        ratelimit["ratelimit.py<br/>client IP, guess limit"]
        roundtoken["roundtoken.py<br/>issue / verify / record_guess"]
        testclock["testclock.py<br/>X-Test-Game-Date middleware<br/>(e2e only)"]
    end

    subgraph services["app/services"]
        game_s["GameService<br/>daily pick, random pick,<br/>hints, guess checking"]
        mascot_s["MascotService<br/>mascot round + guess checking"]
        helpers["public_player / public_college<br/>difficulty_rules, game_today,<br/>next_reset_at, validate_challenge_date,<br/>is_known_college"]
        over_s["overrides.py<br/>extra college names,<br/>fallback conferences"]
        pop_s["popularity.py<br/>tier scoring, weighted picks,<br/>candidate cache"]
        espn_s["espn.py<br/>sync_players / needs_sync<br/>sync_loop (locked)"]
        colors_s["colors.py<br/>college color hint names<br/>(overrides, OKLab)"]
    end

    subgraph analytics["app/analytics"]
        hooks["hooks.py<br/>record_guess / record_mascot_guess"]
        evts["events.py<br/>event validation,<br/>guess_doc"]
        store["store.py<br/>EventWriter queue + thread"]
        dstats["daily_stats.py<br/>Daily player counts and<br/>solved-in-X, 60 s cache per date"]
        a_limit["ratelimit.py<br/>token-bucket limiter"]
        aggr["aggregations.py<br/>admin reports,<br/>Daily player counts"]
    end

    subgraph obs["app/observability"]
        obs_m["middleware, metrics,<br/>logs, tracing (ring buffers),<br/>otel (optional)"]
        persist["persist.py<br/>saved traces: queue + thread"]
    end

    subgraph db["app/db"]
        mongo["MongoDB class<br/>+ collection getters<br/>+ ensure_indexes"]
    end

    subgraph models["app/models"]
        pyd["Pydantic request/response<br/>models"]
    end

    main --> security
    main --> obs_m
    main --> espn_s
    main --> mongo
    main --> testclock
    main --> ratelimit
    main -- "mounts" --> game_r
    main -- "mounts" --> players_r
    obs_m -- "mounts" --> admin_r
    obs_m -- "mounts" --> events_r
    game_r --> game_s
    game_r --> mascot_s
    game_r --> helpers
    game_r --> roundtoken
    game_r --> ratelimit
    game_r --> hooks
    game_r --> dstats
    game_r --> aggr
    players_r --> mongo
    players_r --> helpers
    events_r --> evts
    events_r --> store
    events_r --> a_limit
    events_r --> ratelimit
    admin_r --> obs_m
    admin_r --> aggr
    admin_r --> a_limit
    admin_r --> ratelimit
    obs_m --> persist
    obs_m --> ratelimit
    persist --> mongo
    admin_r -- "passes collections" --> mongo
    hooks --> evts
    hooks --> store
    evts -- "game date override" --> testclock
    dstats --> aggr
    dstats -- "events collection" --> store
    store --> mongo
    store --> ratelimit
    game_s --> pop_s
    game_s --> mongo
    game_s --> over_s
    game_s -- "game date override" --> testclock
    mascot_s --> mongo
    espn_s --> pop_s
    espn_s --> colors_s
    espn_s --> over_s
    espn_s --> mongo
    espn_s -- "invalidate_college_cache" --> game_s
    security --> ratelimit
    security --> a_limit
    game_r -.-> pyd
```

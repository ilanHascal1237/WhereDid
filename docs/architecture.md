# Architecture

## System overview

React talks to FastAPI over REST; FastAPI is the only thing that talks to MongoDB. Player data itself originates from ESPN's public site API and is pulled in by a background sync job, not supplied by the user.

```mermaid
flowchart TB
    subgraph Browser["Browser"]
        UI["React app (Vite)\nApp / GamePage / EndlessPage / MascotPage"]
        LS[("localStorage\nstreak, best scores, difficulty, in-progress daily state")]
        UI <--> LS
    end

    subgraph Backend["FastAPI backend (uvicorn)"]
        Routes["Routes\n/game/*, /players/*"]
        Services["Services\nGameService, MascotService"]
        Sync["espn.py\nbackground sync loop\n(startup + every 6 h if stale)"]
        Routes --> Services
    end

    subgraph Mongo["MongoDB"]
        Players[("players")]
        Challenges[("daily_challenges")]
    end

    ESPN["ESPN Site API\nsite.api.espn.com"]

    UI -- "HTTPS / JSON (axios)" --> Routes
    Services --> Players
    Services --> Challenges
    Sync -- "fetch rosters + college info" --> ESPN
    Sync -- "bulk upsert by espn_id" --> Players
```

Notes:

- Configuration comes from environment variables, parsed and validated in [backend/app/config.py](../backend/app/config.py). See [hosting.md](hosting.md#environment-variables) for the list.
- `GET /health` is liveness only; `GET /ready` checks Mongo and that player data exists. Indexes are created on startup by `ensure_indexes()` in [backend/app/db/\_\_init\_\_.py](../backend/app/db/__init__.py).
- The daily puzzle date is "today" in `GAME_TZ` (default America/New_York), not the server's clock.
- `POST /game/guess` and `POST /game/mascot/guess` are rate limited per IP in memory ([backend/app/ratelimit.py](../backend/app/ratelimit.py)), which assumes a single instance.
- The frontend never talks to ESPN or Mongo directly; all of that is hidden behind the FastAPI routes.
- `localStorage` is purely a client-side convenience (resume today's game, remember streak/best scores/settings) — it is not a source of truth for game data, which always comes from the backend.

## Backend module layering

```mermaid
flowchart LR
    subgraph routes["app/routes"]
        game_r["game.py\n/game/daily-challenge\n/game/hints/{id}\n/game/guess\n/game/endless/next\n/game/mascot/next\n/game/mascot/guess\n/game/reveal/{id}"]
        players_r["players.py\n/players/search\n/players/colleges\n/players/{id}"]
    end

    subgraph services["app/services"]
        game_s["GameService\ndaily pick, random pick,\nhints, guess checking"]
        mascot_s["MascotService\nmascot round + guess checking"]
        helpers["public_player / public_college\ndifficulty_rules\n(answer normalization)"]
        espn_s["espn.py\nsync_players / needs_sync\nsync_loop (locked)"]
    end

    subgraph db["app/db"]
        mongo["MongoDB class\n+ collection getters"]
    end

    subgraph models["app/models"]
        pyd["Pydantic request/response\nmodels"]
    end

    game_r --> game_s
    game_r --> mascot_s
    game_r --> helpers
    players_r --> mongo
    players_r --> helpers
    game_s --> mongo
    mascot_s --> mongo
    espn_s --> mongo
    game_r -.-> pyd
```

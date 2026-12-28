# WhereDid

A daily guessing game where players test their knowledge of NBA and NFL athletes.

## Overview

WhereDid is inspired by the classic game of asking friends "Where did they go to college?" and testing their knowledge of athletes' backgrounds. Our version turns that never-ending rabbit hole into a structured daily guessing game, challenging players to identify NBA and NFL athletes based on strategic hints about their careers and personal details.

Each day features a new mystery player that users must guess using strategic hints. The Daily is the same round for everyone; Endless and Mascot have three difficulty levels.

## Screenshots

| Daily | Daily — solved |
| --- | --- |
| ![Daily mode](images/daily-mode.png) | ![Daily mode, won](images/daily-mode-won.png) |

| Endless | Mascot |
| --- | --- |
| ![Endless mode](images/endless-mode.png) | ![Mascot mode](images/mascot-mode.png) |

| Dark theme | Stats |
| --- | --- |
| ![Daily mode, dark theme](images/daily-mode-dark.png) | ![Stats](images/stats.png) |

These are generated with Playwright against real ESPN data (`cd frontend && npm run screenshots`; see [docs/testing.md](docs/testing.md#screenshots)). Earlier versions of the UI are kept in [images/archive](images/archive) and [images/ui-pass](images/ui-pass) for reference.

## Features

### Game Modes

- **Daily**: One mystery player per day, the same for everyone. Everyone gets 4 guesses and 3 hints, with no difficulty to pick, so results compare. Wins build a daily streak.
- **Endless**: Rapid-fire. Guess the college for as many random players as you can, with one guess per player and 3 lives. Filter by NBA, NFL or both. Your best score is saved for each league and difficulty.
- **Mascot**: You're shown a college mascot and name the school. Same 3-lives format. Many mascots are shared (there are a lot of Bulldogs), so any school that fits every clue shown counts as correct.

### Difficulty

Endless and Mascot have Easy, Medium and Hard. The Daily doesn't: it's one standard round.

| Mode | Easy | Medium | Hard |
| --- | --- | --- | --- |
| Endless | Stars only, 3 hints | Stars + starters, 2 hints | Anyone but deep reserves, 1 hint |
| Mascot | Big programs, conference + colors | 5+ pros, conference | Any school, mascot only |

Player hints are about the college: colors, then conference, then mascot. If ESPN is missing one, a spelling hint (such as the first letter) takes its place.

### Planned Enhancements

- Leaderboards
- Player filtering by team, position, era, etc.
- Additional sports integration

## Data Source

Player data comes from ESPN's public site API (`site.api.espn.com`). No API key is needed.

- Every NBA and NFL team roster is fetched (practice squads are skipped). Players without a college on record are excluded.
- Each college is enriched with its colors and conference from ESPN's college football / men's basketball team endpoints. NBA players get the basketball conference and NFL players the football conference.
- Players are upserted into MongoDB keyed by ESPN id (about 2,600 players from about 260 colleges). Players who drop off every roster (retired, released) are flagged inactive after a complete sync and no longer picked, but kept so past daily challenges still resolve.
- Each player gets a 0-100 `popularity` score and a `tier` (star / starter / role / deep) from depth-chart starter status, salary, experience and position, plus a hand-curated list of household names in `backend/app/data/stars.json`. Modes draw from tiers instead of using seasons played. See [docs/gameplay.md](docs/gameplay.md).

The backend syncs automatically on startup when the database is empty or the data is more than 7 days old. This runs in the background and takes about 15 seconds. To sync manually:

```bash
cd backend
python ./scripts/sync_players.py        # both leagues
python ./scripts/sync_players.py NBA    # one league
```

Set `AUTO_SYNC=false` in `backend/.env` to turn off the startup sync. `scripts/seed_players.py` still inserts a small offline sample set. The ESPN sync removes those sample players once real data is loaded.

## Tech Stack

- **Frontend**: React 19 + TypeScript, built with Vite 8, Axios for HTTP, plain CSS
- **Backend**: FastAPI (Python 3.15), one uvicorn worker
- **Database**: MongoDB (Atlas M0 in production)
- **Tests**: pytest, Vitest, Playwright
- **Hosting**: Cloudflare Pages (frontend), Render (API, Docker), MongoDB Atlas

## Getting Started

### Prerequisites

- Node.js 20.19+ (for frontend; Vite 8 and ESLint 10 need it)
- Python 3.15 (for backend; matches CI, Docker and `backend/.python-version`)
- MongoDB 5.0+ (local or Atlas)

### Backend Setup

```bash
cd backend
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt   # runtime + test deps; the image installs requirements.txt
cp .env.example .env            # then set MONGODB_URL if not using local MongoDB
```

### Python dependencies

The `.txt` files in `backend/` are generated locks: every package, including transitive ones, is pinned with its sha256 hashes, and pip refuses anything that doesn't match. Never edit them by hand. You edit the `.in` files:

| You edit | Generated lock | Used by |
|---|---|---|
| `requirements.in` (runtime, direct deps only) | `requirements.txt` | Docker image, `pip-audit` |
| `requirements-dev.in` (runtime + pytest, httpx2) | `requirements-dev.txt` | CI, e2e, local tests |
| `requirements-otel.in` (runtime + OpenTelemetry) | `requirements-otel.txt` | optional trace export |

To add or upgrade a dependency:

1. Edit the version (or add the line) in the right `.in` file. Runtime packages go in `requirements.in`; the other two include it.
2. Re-compile all three locks with Python 3.15 (the version the image and CI use), runtime first, because the other two are constrained to its versions:
   ```bash
   cd backend
   python3.15 -m venv /tmp/pip-tools && /tmp/pip-tools/bin/pip install pip-tools
   for f in requirements requirements-dev requirements-otel; do
     /tmp/pip-tools/bin/pip-compile --generate-hashes --allow-unsafe --strip-extras \
       --no-emit-index-url -o "$f.txt" "$f.in"
   done
   ```
   Add `--upgrade-package <name>` to move a transitive package (one that isn't in a `.in` file) to its latest version.
3. Install with `pip install -r requirements-dev.txt`, run `python -m pytest -q`, and commit the `.in` and `.txt` files together.

Dependabot (weekly, into `maxbranch`) does the same thing: it bumps the pin in the `.in` file and regenerates the locks with hashes.

### Frontend Setup

```bash
cd frontend
npm install
```

In development the app calls `http://127.0.0.1:8000`. To point it at a different API, create `frontend/.env.local` with `VITE_API_URL=...`. A production build (`npm run build`) fails without `VITE_API_URL`. See [frontend/.env.example](frontend/.env.example). Backend settings are documented in [backend/.env.example](backend/.env.example).

### Running the Project

1. Start MongoDB (`mongod`, or use an Atlas connection string in `backend/.env`).
2. Start the backend from `backend/`:
   ```bash
   uvicorn main:app --reload --host 0.0.0.0 --port 8000
   ```
   The API is at `http://localhost:8000`, with docs at `http://localhost:8000/docs`. On first start it pulls players from ESPN in the background.
3. Start the frontend from `frontend/`:
   ```bash
   npm run dev
   ```
   The app is at `http://localhost:5173`.

Or start all three at once, with fictional players and no setup, with `scripts/local.sh up` (see [docs/testing.md](docs/testing.md#going-through-the-app-by-hand)).

### Build for Production

```bash
cd frontend && VITE_API_URL=https://your-api.example.com npm run build   # static site in frontend/dist
cd backend && python main.py        # or: docker build -t wheredid-api backend
```

Run the API with **exactly one worker**. The ESPN sync loop and the rate-limit table live in the process, so several workers (for example `gunicorn -w 4`) would each run their own sync and keep separate rate limits. `python main.py` and the Docker image both start a single uvicorn worker on `$PORT`. Production deploys are covered in [docs/deploy.md](docs/deploy.md).

### API Overview

Interactive docs are at `/docs` in development (turned off in production).

| Endpoint | Purpose |
| --- | --- |
| `GET /game/daily-challenge?date=` | Today's player (the same for everyone all day, with 4 guesses), plus a signed `roundToken`, `timeZone` and `nextResetAt` |
| `GET /game/daily-stats?date=` | `{date, players, finished, solved, solvedRate, buckets, results}` for one Daily (today by default): distinct anonymous players who started it, finished it and solved it, and `solvedRate` = solved ÷ finished as a whole percent (null until someone finishes). Shown from the first player; raising `DAILY_STATS_MIN_PLAYERS` (default 1) nulls everything but `players` below that many. `buckets` counts how many finishers reported each streak, win-rate and games-played bucket, for "Top X%" in Stats. `results` is `{finished, solvedIn, missed}` across every Daily player (`solvedIn[i]` = solved in `i + 1` guesses, first result per player), or null until someone finishes. Cached for a minute; only today and past dates |
| `GET /game/hints/{player_id}?difficulty=` | College hints for a player (`standard` is the Daily's 3) |
| `POST /game/guess` | Check a college guess. Send the `round_token`; the reply carries the updated token, the outcome, and the answer once the round is over |
| `GET /game/reveal/{player_id}?round_token=` | The answer, only for a finished round (403 otherwise) |
| `GET /game/endless/next?league=&difficulty=&exclude=` | Random player for Endless mode, with hints and a round token |
| `GET /game/mascot/next?difficulty=&exclude=` | Random mascot for Mascot mode, with a round token |
| `POST /game/mascot/guess` | Check a mascot guess |
| `GET /players/colleges?q=` | College name autocomplete |
| `GET /players/search?q=` and `GET /players/{id}` | Player lookup (the answer is never included) |
| `POST /events` | Anonymous gameplay analytics from the browser (see [docs/observability.md](docs/observability.md)) |
| `GET /admin/*` | Owner-only admin data (`overview`, `metrics`, `logs`, `traces`, `analytics`), with `Authorization: Bearer $ADMIN_TOKEN`. The site shows it at `#admin` |
| `GET /health`, `GET /ready` | Liveness (never touches the database) and readiness (database up and players loaded) |

Round tokens keep the answer hidden until a round ends; see [docs/round-tokens.md](docs/round-tokens.md).

## Game Rules

1. Each day a star NBA or NFL player is chosen as the daily mystery player (no repeats within 120 days). See [docs/gameplay.md](docs/gameplay.md) for how fame is scored.
2. You get 4 guesses to name the college they attended.
3. Hints are about the college: colors, conference and mascot. They stay hidden until you press "Show hint". The Daily has 3; harder Endless levels have fewer.
4. Common variants are accepted: "University of Michigan", "Michigan" and "MICH" all count.
5. When the round ends, the college and its logo are revealed, and Daily shows a result ticket with your streak and a "Copy result" button for sharing. Progress and streaks are saved in your browser, not in an account.

## Project Structure

```
WhereDid/
├── frontend/
│   ├── src/
│   │   ├── components/   # GameBoard, StreakGame (Endless/Mascot loop), ResultTicket, HintReveal,
│   │   │                 # GuessList, CollegeInput, PlayerCard, InfoDialog (help + stats), Countdown
│   │   ├── pages/        # GamePage (Daily), EndlessPage, MascotPage, admin/ (owner view at #admin)
│   │   ├── services/     # API client, localStorage, stats and share text, analytics, theme
│   │   └── types/
│   ├── e2e/              # Playwright end-to-end tests and seed data
│   ├── smoke/            # read-only smoke test of production (npm run test:smoke)
│   ├── screenshots/      # Playwright script that regenerates images/ (npm run screenshots)
│   └── public/_headers   # security headers (CSP) for Cloudflare Pages
├── backend/
│   ├── app/
│   │   ├── routes/       # game, players, events (analytics), admin
│   │   ├── services/     # game logic; espn.py = ESPN sync; popularity.py = fame score and tiers;
│   │   │                 # colors.py = college color hint names; overrides.py = fixes for ESPN gaps
│   │   ├── analytics/    # batched event writer, aggregations for the admin view, "players today" count
│   │   ├── observability/  # request logs, metrics and traces (in memory, optional OTLP)
│   │   ├── roundtoken.py # signed round tokens
│   │   ├── security.py   # rate limits, body size limit, security headers
│   │   ├── ratelimit.py  # client IP, guess rate limit
│   │   ├── testclock.py  # X-Test-Game-Date for e2e tests (refused in production)
│   │   ├── config.py     # env var parsing and production checks
│   │   ├── data/         # stars.json, hand-curated household names
│   │   ├── models/
│   │   └── db/
│   ├── scripts/          # sync_players.py, seed_players.py, seed_e2e.py, backup_db.sh, recolor_colleges.py
│   ├── tests/            # pytest
│   ├── Dockerfile
│   └── main.py
├── scripts/              # local.sh (run the whole app locally), browse.mjs (use it from a terminal)
├── docs/                 # architecture, deploy, hosting, security, testing, backlog...
├── images/               # README screenshots
├── CHANGELOG.md          # every release into main, with revert notes
├── render.yaml           # Render Blueprint for the API
└── .github/workflows/    # CI, CodeQL, e2e, AI review, gated Pages deploy, production smoke test
```

## Documentation

Everything is in [docs/](docs/); start with [docs/README.md](docs/README.md). Outstanding work is tracked in [docs/backlog.md](docs/backlog.md).

- [docs/architecture.md](docs/architecture.md), [state-diagrams.md](docs/state-diagrams.md), [sequence-diagrams.md](docs/sequence-diagrams.md): how the code fits together (Mermaid)
- [docs/deployment-architecture.md](docs/deployment-architecture.md): the live deployment and how it scales, as diagrams
- [docs/hosting.md](docs/hosting.md): why the $0 stack (Cloudflare Pages + Render free + Atlas M0), env vars, and when to scale up
- [docs/deploy.md](docs/deploy.md): the go-live runbook, keep-alive and smoke test
- [docs/backups.md](docs/backups.md) and [docs/data-migration.md](docs/data-migration.md): database exports, and moving hosts
- [docs/security.md](docs/security.md) and [docs/round-tokens.md](docs/round-tokens.md): threat model and how answers stay hidden
- [docs/observability.md](docs/observability.md): admin view, logs, metrics, traces and analytics
- [docs/gameplay.md](docs/gameplay.md): popularity score and tiers per mode
- [docs/design-system.md](docs/design-system.md): colors, type, spacing and components
- [docs/testing.md](docs/testing.md): unit and end-to-end tests, and regenerating screenshots

## End-to-end tests

Playwright tests in `frontend/e2e/` drive the built frontend against the real API and a MongoDB database (`wheredid_e2e`) seeded with fixed fixture data. They run in a desktop browser and a 360px phone-sized one. Run them locally with:

```bash
cd frontend
npx playwright install chromium   # once
npm run test:e2e                  # needs MongoDB; set E2E_MONGODB_URL if it isn't on 127.0.0.1:27017
```

In CI they run on pull requests into `main` and `maxbranch`, on every push to `maxbranch`, and by hand from the Actions tab. See [docs/testing.md](docs/testing.md) for the seed, the environment variables and debugging with the trace viewer.

## CI and Deployment

GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs on every push and PR to `main` and `maxbranch`: backend `pytest` on Python 3.15 (no live MongoDB needed), frontend `npm run lint`, `npm test` (Vitest) and `npm run build` on Node 20, and `pip-audit` and `npm audit`. [.github/workflows/codeql.yml](.github/workflows/codeql.yml) runs CodeQL. [.github/workflows/docker.yml](.github/workflows/docker.yml) builds the backend image the way Render does, starts it and checks `/health` (a required check), and scans it with Trivy (report only). [.github/workflows/e2e.yml](.github/workflows/e2e.yml) runs the Playwright suite against a MongoDB service container on PRs into `main` and `maxbranch`, on pushes to `maxbranch`, and on manual dispatch. On same-repo PRs into `main`, [.github/workflows/ai-review.yml](.github/workflows/ai-review.yml) runs a Claude agent that reviews the diff and the open review comments and fixes them by priority on an `ai-fix/...` branch for the owner to merge, then an AI test agent that writes tests for the change and runs the regression again with them (see [docs/ci-agents.md](docs/ci-agents.md)). After each deploy of `main`, and daily, [.github/workflows/smoke.yml](.github/workflows/smoke.yml) checks the live site and API read-only (health, readiness, CORS, CSP, and today's Daily in headless Chromium) and opens an issue if they fail. [.github/workflows/pages-deploy.yml](.github/workflows/pages-deploy.yml) starts the production Pages deploy once the checks on a `main` commit pass. [docs/ci.md](docs/ci.md) has diagrams of the whole CI pipeline.

Production runs the backend on Render's free tier (configured by [render.yaml](render.yaml), building `backend/Dockerfile`) and the frontend on Cloudflare Pages at <https://wheredid.pages.dev>, with data in MongoDB Atlas M0. An UptimeRobot monitor on `/health` keeps the free Render service awake. Render deploys a `main` commit only after its GitHub checks pass. Pages does the same through a deploy hook that [.github/workflows/pages-deploy.yml](.github/workflows/pages-deploy.yml) calls ([docs/deploy.md](docs/deploy.md#gated-production-deploys)). See [docs/deploy.md](docs/deploy.md) and [docs/deployment-architecture.md](docs/deployment-architecture.md).

## Contributing

Work happens on short-lived feature branches:

1. Branch from `maxbranch`, the integration branch (`git switch -c fix/thing origin/maxbranch`).
2. Open a PR into `maxbranch`. It needs `Backend (pytest)`, `Frontend (lint + build)`, both CodeQL analyses, `Playwright (Chromium)` and `Docker image (build)` green before it can merge.
3. When `maxbranch` is ready to ship, open a PR from `maxbranch` into `main`, and add its entry to [CHANGELOG.md](CHANGELOG.md) (what changed, and anything a revert would need to know). The same checks run again; merging deploys. To undo a release, see [docs/deploy.md](docs/deploy.md#how-to-roll-back).

`main` is protected, admins included. `maxbranch` isn't, but its PRs run the same checks, and every push to it runs CI and e2e. Dependabot PRs target `maxbranch` too. See [docs/deployment-architecture.md](docs/deployment-architecture.md#2-how-a-change-reaches-production).

## License

_To be updated_

## Authors

- ilanHascal1237
- maxosorio

---

_Last updated: December 21, 2026_

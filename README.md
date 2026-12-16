# WhereDid

A daily guessing game where players test their knowledge of NBA and NFL athletes.

## Overview

WhereDid is inspired by the classic game of asking friends "Where did they go to college?" and testing their knowledge of athletes' backgrounds. Our version turns that never-ending rabbit hole into a structured daily guessing game, challenging players to identify NBA and NFL athletes based on strategic hints about their careers and personal details.

Each day features a new mystery player that users must guess using strategic hints. The game features three difficulty levels to accommodate players of all knowledge levels.

## Screenshots

| Daily | Daily — solved |
| --- | --- |
| ![Daily mode](images/daily-mode.png) | ![Daily mode, won](images/daily-mode-won.png) |

| Endless | Mascot |
| --- | --- |
| ![Endless mode](images/endless-mode.png) | ![Mascot mode](images/mascot-mode.png) |

Earlier versions of the UI are kept in [images/archive](images/archive) for reference.

## Features

### Game Modes

- **Daily**: One mystery player per day, the same for everyone. Guess where they went to college before you run out of guesses. Wins build a daily streak.
- **Endless**: Rapid-fire. Guess the college for as many random players as you can, with one guess per player and 3 lives. Filter by NBA, NFL or both. Your best score is saved for each league and difficulty.
- **Mascot**: You're shown a college mascot and name the school. Same 3-lives format. Many mascots are shared (there are a lot of Bulldogs), so any school that fits every clue shown counts as correct.

### Difficulty

Every mode has Easy, Medium and Hard:

| Mode | Easy | Medium | Hard |
| --- | --- | --- | --- |
| Daily | 3 hints, 6 guesses | 2 hints, 4 guesses | 1 hint, 3 guesses |
| Endless | Stars only, 3 hints | Stars + starters, 2 hints | Anyone but deep reserves, 1 hint |
| Mascot | Big programs, conference + colors | 5+ pros, conference | Any school, mascot only |

Player hints are about the college: colors, then conference, then mascot.

### Planned Enhancements

- Leaderboards
- Social sharing of results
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

- **Frontend**: React 18 + TypeScript
- **Frontend Build Tool**: Vite
- **Frontend HTTP Client**: Axios
- **Backend**: FastAPI (Python)
- **Database**: MongoDB
- **Styling**: CSS3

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
pip install -r requirements.txt
cp .env.example .env            # then set MONGODB_URL if not using local MongoDB
```

### Frontend Setup

```bash
cd frontend
npm install
```

Optionally create `frontend/.env.local` with `VITE_API_URL=http://127.0.0.1:8000` to point the app at a different API. See [frontend/.env.example](frontend/.env.example). Backend settings are documented in [backend/.env.example](backend/.env.example).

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

### Build for Production

```bash
cd frontend && npm run build        # static site in frontend/dist
cd backend && python main.py        # or: docker build -t wheredid-api backend
```

Run the API with **exactly one worker**. The ESPN sync loop and the rate-limit table live in the process, so several workers (for example `gunicorn -w 4`) would each run their own sync and keep separate rate limits. `python main.py` and the Docker image both start a single uvicorn worker on `$PORT`. Production deploys are covered in [docs/deploy.md](docs/deploy.md).

### API Overview

| Endpoint | Purpose |
| --- | --- |
| `GET /game/daily-challenge?difficulty=` | Today's player (stable for the whole day) |
| `GET /game/hints/{player_id}?difficulty=` | College hints for a player |
| `POST /game/guess` | Check a college guess |
| `GET /game/reveal/{player_id}` | Reveal the answer after a round ends |
| `GET /game/endless/next?league=&difficulty=&exclude=` | Random player for Endless mode |
| `GET /game/mascot/next?difficulty=&exclude=` | Random mascot for Mascot mode |
| `POST /game/mascot/guess` | Check a mascot guess |
| `GET /players/colleges?q=` | College name autocomplete |

## Game Rules

1. Each day a star NBA or NFL player is chosen as the daily mystery player (no repeats within 120 days). See [docs/gameplay.md](docs/gameplay.md) for how fame is scored.
2. You get a limited number of guesses (based on difficulty) to name the college they attended.
3. Hints are about the college: colors, conference and mascot. Harder modes show fewer.
4. Common variants are accepted: "University of Michigan", "Michigan" and "MICH" all count.
5. When the round ends, the college and its logo are revealed. Progress and streaks are saved in your browser.

## Project Structure

```
WhereDid/
├── frontend/src/
│   ├── components/   # GameBoard, StreakGame (endless/mascot loop), CollegeInput, PlayerCard, OptionPicker
│   ├── pages/        # GamePage (daily), EndlessPage, MascotPage
│   ├── services/     # API client + localStorage helpers
│   └── types/
└── backend/
    ├── app/
    │   ├── routes/       # /game and /players endpoints
    │   ├── services/     # game logic; espn.py = ESPN ingestion
    │   ├── models/
    │   └── db/
    ├── scripts/          # sync_players.py (ESPN), seed_players.py (offline sample)
    └── main.py
```

## Documentation

Architecture, state machine and sequence diagrams (Mermaid) live in [docs/](docs/):

- [docs/architecture.md](docs/architecture.md)
- [docs/state-diagrams.md](docs/state-diagrams.md)
- [docs/sequence-diagrams.md](docs/sequence-diagrams.md)
- [docs/gameplay.md](docs/gameplay.md): popularity score, tiers per mode, proposed UX changes
- [docs/hosting.md](docs/hosting.md): hosting plan ($0: Cloudflare Pages + Render free + MongoDB Atlas M0)
- [docs/deploy.md](docs/deploy.md): step-by-step deploy runbook, keep-alive, and post-deploy smoke test
- [docs/design-system.md](docs/design-system.md): colors, type, spacing and components used by the frontend
- [docs/testing.md](docs/testing.md): unit and end-to-end tests, seed data, debugging failures

## End-to-end tests

Playwright tests in `frontend/e2e/` drive the built frontend against the real API and a MongoDB database (`wheredid_e2e`) seeded with fixed fixture data. They run in a desktop browser and a 360px phone-sized one. Run them locally with:

```bash
cd frontend
npx playwright install chromium   # once
npm run test:e2e                  # needs MongoDB; set E2E_MONGODB_URL if it isn't on 127.0.0.1:27017
```

In CI they run on pull requests into `main` and can be started by hand from the Actions tab. See [docs/testing.md](docs/testing.md) for the seed, the environment variables and debugging with the trace viewer.

## CI and Deployment

GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs on every push and PR to `main` and `maxbranch`: backend `pytest` on Python 3.15 (no live MongoDB needed) and frontend `npm run lint` and `npm run build` on Node 20. [.github/workflows/e2e.yml](.github/workflows/e2e.yml) runs the Playwright suite against a MongoDB service container on PRs into `main` and on manual dispatch.

Production runs the backend on Render's free tier (configured by [render.yaml](render.yaml), building `backend/Dockerfile`) and the frontend on Cloudflare Pages at <https://wheredid.pages.dev>, with data in MongoDB Atlas M0. An UptimeRobot monitor on `/health` keeps the free Render service awake. See [docs/deploy.md](docs/deploy.md).

## Contributing

_To be updated_

## License

_To be updated_

## Authors

- ilanHascal1237
- maxosorio

---

_Last updated: November 3, 2026_

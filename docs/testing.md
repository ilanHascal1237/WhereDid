# Testing

| Suite | Where | Command | Runs in CI |
| --- | --- | --- | --- |
| Backend unit tests | `backend/tests/` | `cd backend && pytest -q` | every push and PR (`ci.yml`) |
| Frontend unit tests | `frontend/src/**/*.test.{ts,tsx}` | `cd frontend && npm test` | every push and PR (`ci.yml`) |
| End-to-end (browser) | `frontend/e2e/` | `cd frontend && npm run test:e2e` | PRs into `main` and `maxbranch`, pushes to `maxbranch`, and by hand (`e2e.yml`) |

On same-repo PRs into `main`, an AI agent also reviews and fixes the PR, and when code changed an AI test agent writes tests for it. Any tests it writes (pytest and Vitest only) run through `ci.yml` again (`ai-tests.yml`). See [ci-agents.md](ci-agents.md), and [ci.md](ci.md) for diagrams of what runs when.

## Going through the app by hand

To try the app yourself, without writing or running a test, start all of it with one command. It works in a fresh cloud container and on a laptop, and only needs Node, Docker (or a MongoDB on `127.0.0.1:27017`) and uv or Python 3.15.

```bash
scripts/local.sh up       # installs what's missing, then starts MongoDB, the API and the site
scripts/local.sh seed     # wipe the local data and start over
scripts/local.sh status   # what's running, and where the logs are
scripts/local.sh down     # stop it all
```

The site is at <http://127.0.0.1:5173> and the API at <http://127.0.0.1:8000>. Both reload when you edit the code. The admin view is at `/#admin`, and `status` prints its local token. The data is the e2e suite's [fictional players](#how-the-seed-works), so there are no headshots or logos, in a database of its own, `wheredid_local_e2e`. The script always uses MongoDB on `127.0.0.1` and ignores `backend/.env`, so it can't touch a real database. The rate limits are the API's defaults, unlike in the e2e suite.

Without a screen (Claude in a cloud session, for example), use the site through `scripts/browse.mjs`. It keeps one browser open between commands, so you can look, act and look again:

```bash
node scripts/browse.mjs open                       # prints the page as text
node scripts/browse.mjs click Close                # by the name a player sees
node scripts/browse.mjs fill "College guess" duke
node scripts/browse.mjs press ArrowDown
node scripts/browse.mjs press Enter
node scripts/browse.mjs shot /tmp/daily.png        # then look at the picture
node scripts/browse.mjs problems                   # console errors and failed requests
node scripts/browse.mjs help                       # everything else: phone or desktop, new player, ...
```

It starts as a new player on a 360px phone. This is for looking around, and doesn't replace a test for what you changed.

## End-to-end tests

Playwright drives Chromium against the real app: the built frontend (`vite preview`), the real FastAPI backend and a real MongoDB database, `wheredid_e2e`, loaded with a small fixed dataset. Each test runs twice, in a desktop browser and in a 360×740 phone-sized one with touch emulation.

The suite covers Daily (winning with keyboard autocomplete, losing, repeated guesses, hints, reload and resume, stats, share text), streaks kept in `localStorage` (seeded earlier days, reload and a second tab, a missed day (also with Stats opened from Endless or Mascot before Daily loads), a loss, the midnight rollover (with `page.clock` for the browser and a test-only game date for the API, then guessing on the new day), old save formats, blocked storage), round-token protection of the answer, Endless and Mascot, the offline and "data syncing" error states, the theme toggle, horizontal scroll at 360px, the admin view, the build's `version.json`, the players-today line, the "Top X%" notes, the solved-in-X block, and axe accessibility checks.

Every test also fails on:

- an uncaught page error or a console error (a test can allow a specific, expected one, like the 403 it provokes on purpose)
- any request that isn't to the app or the e2e API. Google Fonts is answered locally with an empty stylesheet, and nothing reaches ESPN.

Browser analytics (`POST /events`) are recorded by the test harness instead of being sent, except in `community-stats.spec.ts`, which lets its own page's events reach the API. The API rate limits `/events` per IP, and the whole suite shares one IP. Tests can assert on the recorded events.

### Running locally

You need MongoDB, Python 3.15 with `backend/requirements-dev.txt` installed, and Node 20.19 or newer (Vite 8 and ESLint 10 need it).

```bash
cd frontend
npm ci
npx playwright install chromium        # once
npm run test:e2e
```

In a cloud container, `scripts/local.sh e2e` does all of that and runs the suite with the Chromium that is already there. It passes its arguments on, for example `scripts/local.sh e2e -g "repeated guess"`.

`npm run test:e2e` does the following:

1. Builds the frontend into `frontend/dist-e2e/` with `VITE_API_URL=http://127.0.0.1:8200`. This is a separate folder, so it never overwrites `dist/`.
2. Starts the API on port 8200 (`AUTO_SYNC=false`, a fixed `ADMIN_TOKEN` and `ROUND_TOKEN_SECRET`, `APP_ENV=development`, guess rate limit off, app-wide rate limits raised to 100,000 a minute, every trace saved, and the test-only `ALLOW_TEST_GAME_DATE=true` and `TEST_DAILY_STATS_CACHE_SECONDS=0`; the full list is in `frontend/e2e/env.ts`) and `vite preview` on port 4273.
3. Seeds the database (see below), runs the tests, then stops both servers.

The defaults suit CI. Locally you can override them with these environment variables:

| Variable | Default | Use |
| --- | --- | --- |
| `E2E_MONGODB_URL` | `$MONGODB_URL`, else `mongodb://127.0.0.1:27017` | MongoDB server |
| `E2E_DATABASE_NAME` | `wheredid_e2e` | Must end in `_e2e`. It is wiped on every run. |
| `E2E_PYTHON` | `backend/venv/bin/python` if it exists, else `python3` | Python with the backend's requirements |
| `E2E_API_PORT`, `E2E_WEB_PORT` | `8200`, `4273` | Ports for the API and the site |
| `E2E_SKIP_BUILD=1` | | Reuse the last `dist-e2e/` build |
| `E2E_REUSE_SERVERS=1` | | Use servers that are already running on those ports |
| `PLAYWRIGHT_CHANNEL` | | For example `chrome`, to use the installed Google Chrome |

Playwright's own Chromium needs macOS 13 or later. On older Macs the config uses the installed Google Chrome automatically.

Some useful variations:

```bash
npx playwright test e2e/daily.spec.ts          # one file
npx playwright test -g "repeated guess"        # tests whose title matches
npx playwright test --project=mobile           # only the 360px phone project
npx playwright test --headed --workers=1       # watch it run
npx playwright test --ui                       # interactive runner
```

When you're done, drop the database with `cd backend && DATABASE_NAME=wheredid_e2e MONGODB_URL=... python scripts/seed_e2e.py --drop`.

### How the seed works

[`frontend/e2e/fixtures/seed.json`](../frontend/e2e/fixtures/seed.json) holds 35 fictional players at 17 real schools, with conferences, colors and mascots. It covers both leagues and every tier, and includes a long snapper and a deep reserve, which are never picked. It has 15 Alabama players and 5 Duke players, so Mascot Easy (15+ pros) and Medium (5+) both have schools. Player ids are fixed.

[`backend/scripts/seed_e2e.py`](../backend/scripts/seed_e2e.py) drops the e2e database, inserts those players, and stores the fixture's `dailyPlayerId` as the Daily pick for yesterday, today and tomorrow in `GAME_TZ`. A run that crosses midnight still knows the answer. Then it creates the indexes. It refuses any database whose name doesn't end in `_e2e`. Playwright's global setup runs it before the tests, and CI also runs it as its own step.

The tests read the same JSON file, so they know the Daily answer, every player's college and every mascot's school. Endless and Mascot rounds are random, so a test reads the player or mascot on screen and looks up the answer. To change the data, edit only `seed.json`.

### Moving the API's game date (test only)

`page.clock` only moves the browser's clock; the API decides which Daily is today from its own. The e2e API runs with `ALLOW_TEST_GAME_DATE=true` (set in `frontend/e2e/env.ts`), which lets a request send `X-Test-Game-Date: YYYY-MM-DD` and be served as if that were today in `GAME_TZ`: that day's Daily, a round token for it, and `nextResetAt` at the next midnight (see [`backend/app/testclock.py`](../backend/app/testclock.py)). It's per request, so the other tests running in parallel against the same API still see the real date. The rollover test in `streak-persistence.spec.ts` adds the header to its own page's API requests once the browser clock passes midnight.

It must never be on in production, where anyone could send the header and play tomorrow's Daily. The API refuses to start with it when `APP_ENV=production` or on Render or Railway (even with `APP_ENV` set to something else), the middleware refuses to be installed in production, and `backend/tests/test_testclock.py` checks those guards and that `render.yaml` and the Dockerfile never set it.

### The "players today" count (test only)

`community-stats.spec.ts` checks the "N opened · M finished · X% solved" line end to end: it lets its own page's analytics events reach the API (the guard in `fixtures.ts` answers `/events` locally for every other test), plays the Daily as one player, then clears localStorage to become a second anonymous player, and checks the line on the Daily screen goes up, and that a player who hasn't finished sees the count without the solve rate. The API normally caches the count for 60 s per date, so the e2e API runs with `TEST_DAILY_STATS_CACHE_SECONDS=0` (set in `frontend/e2e/env.ts`). Like the game-date flag, the API refuses to start with it in production or on Render or Railway, and `backend/tests/test_daily_stats.py` checks that and that the deploy config never sets it. The desktop and mobile runs share one database, so the test only asserts "at least" counts. Each run posts 4 real events per project and `POST /events` allows a burst of 20 per IP, so `--repeat-each` above 2, or quick reruns against a reused API, get 429s.

`standing.spec.ts` checks the "Top X%" notes in the Stats tab: that the `daily_finish` event the guard captures carries the four stat buckets, and that the notes show (or don't, without any reports) for fixed bucket counts. It swaps only the `buckets` field of the real `/game/daily-stats` response, keeping the API's date, because the real counts depend on whoever else played in the run. That the API accepts and counts the buckets is covered by `backend/tests/test_daily_buckets.py`.

### How everyone did today (solved in X)

`solved-in.spec.ts` has another player solve the Daily through the API (the bars only show from the second finisher), plays it, waits until the API counts at least two results, reloads and checks the ticket's "How everyone did today" block: a first-guess win has a "You beat X% of players" (or "Everyone solved it today") headline and the 1-guess row marked as yours, and a loss marks Missed and says how many players missed or solved it. The counts come from `daily_result`, which the API writes itself in `POST /game/guess`, so this spec needs no real `/events` and isn't affected by their rate limit. Other specs and the other browser project play the Daily in the same database at the same time, so it never asserts exact percents.

### Debugging a failure

A failed test keeps a trace (`trace: 'retain-on-failure'`) and a screenshot in `frontend/test-results/`. The HTML report is in `frontend/playwright-report/`.

```bash
npx playwright show-report                                     # HTML report, with links to traces
npx playwright show-trace test-results/<test-folder>/trace.zip # one trace
```

The trace viewer shows every action with DOM snapshots before and after, plus console output, network requests (including the API's responses) and the test source. Start at the failed step and look at the network tab for the API call behind it.

In CI, a failed run uploads `playwright-report/` and `test-results/` as the `playwright-report` artifact. Download it from the run's summary page, unzip it, then run `npx playwright show-report playwright-report` or open a `trace.zip` at <https://trace.playwright.dev>. The trace is processed in your browser and isn't uploaded.

### When a CI run fails

Before re-running, open the failed job and see which step failed (`gh run view <run-id> --log-failed`):

- **"Set up job" or "Initialize containers"** (for example, the Mongo image pull): an infrastructure problem, not your change. A re-run gets the same result while the outside service is down, and every attempt sends another failure email. Wait, or fix the cause, such as the image source in `e2e.yml`.
- **"Install …" steps** (`npm ci`, `pip install`): usually a dependency conflict, such as a Dependabot bump that needs a partner package. Fix the versions; a re-run won't help. "Hashes are required" or "do not match the hashes" means a `.txt` lock is out of date with its `.in` file or was edited by hand: re-compile it (README, "Python dependencies").
- **"Run Playwright"**: a real test failure. Read the report and traces as above. The suite has no retries on purpose, so treat a one-off failure as a bug to find, not something to re-run away.

### Writing tests

- Import `test` and `expect` from `e2e/fixtures.ts`, not from `@playwright/test`, so the network and console guards apply.
- Select by role and accessible name (`getByRole('button', { name: 'Stats' })`), not by CSS classes. If something has no good name, that's usually an accessibility bug in the app.
- Don't add retries or sleeps. Wait for the API response or the UI state you need. A flaky test is a bug in the test or in the app.
- The axe check fails on any serious or critical violation. Known ones are listed with a reason in `KNOWN_ISSUES` in `e2e/a11y.spec.ts`. Remove an entry once it's fixed.

## Production smoke test

`npm run test:smoke` (from `frontend/`) runs `playwright.smoke.config.ts` and `smoke/production.smoke.ts` against the **live** site and API: no local servers and no database. It's read-only, and the normal e2e suite (`testDir: ./e2e`) never picks it up. `.github/workflows/smoke.yml` runs it after each deploy and daily; what it checks and how it waits for a new release are in [ci.md](ci.md#5-post-deploy-smoke-test). Point it elsewhere with `SMOKE_SITE_URL` and `SMOKE_API_URL`.

## Screenshots

The README screenshots in `images/` are made by a Playwright script, so they can be redone whenever the UI changes:

```bash
cd frontend
SHOTS_MONGODB_URL=mongodb://127.0.0.1:27017 npm run screenshots
```

It uses `playwright.screenshots.config.ts` and `screenshots/readme.shots.ts`, separately from the e2e suite:

- **Real data.** The API starts on port 8210 against the database `wheredid_shots` with `AUTO_SYNC=true`, so it pulls the current NBA and NFL rosters from ESPN, and headshots and logos load from ESPN as in production. The first run waits for that sync (a few minutes). Later runs against the same database skip it while the data is under 7 days old. Analytics are off.
- **The site** is built into `frontend/dist-shots/` and served by `vite preview` on port 4283. The ports differ from the e2e suite's (8200 and 4273), so both can run at once. Override them with `SHOTS_API_PORT` and `SHOTS_WEB_PORT`, and the database with `SHOTS_DATABASE_NAME`.
- **The daily player is today's real pick.** The script learns the answer by losing a throwaway round over the API, then plays the round shown in the screenshots. The browser is seeded with a six-day streak and ten earlier dailies, so the result ticket and stats look lived-in.
- **Output:** phone-sized (420px wide at 2x) PNGs in `images/`: `daily-mode.png`, `daily-mode-won.png`, `daily-mode-dark.png`, `stats.png`, `endless-mode.png` and `mascot-mode.png`. Check them before committing; a failed run leaves the previous images in place.

`images/ui-pass/` holds the before and after shots from the December 2026 redesign and isn't regenerated.

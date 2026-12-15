# Backlog

Outstanding work that isn't done yet, so it isn't lost between sessions. When you finish an item, delete it here in the same PR. When you find new follow-up work, add it here instead of leaving it in a chat or a PR comment.

Items marked **[YOU]** need the owner (accounts, secrets, dashboards). Everything else can be done in code.

_Last updated: 2026-12-15._

## CI/CD: strengthen the pipeline end to end

Today, every push and PR to `main` and `maxbranch` runs `ci.yml`: backend pytest, plus frontend lint, unit tests (vitest) and build. Playwright end-to-end tests (`e2e.yml`) run only on PRs into `main` and by hand. Render and Cloudflare Pages deploy on their own when `main` changes, whether or not CI passed.

- [ ] **Gate deploys on CI.** Set Render's `autoDeployTrigger` in `render.yaml` to deploy only after GitHub checks pass (`checksPass`), so a red build never goes live. Check Cloudflare Pages has an equivalent, or deploy Pages from a workflow step after CI instead of its own Git integration.
- [ ] **[YOU] Branch protection on `main`.** Require `ci.yml` and `e2e.yml` to pass, require a PR (no direct pushes), and block force-pushes.
- [ ] **Post-deploy smoke test.** After Render and Pages deploy, a workflow hits `https://wheredid.pages.dev`, the API's `/health` and `/ready`, and loads today's daily, then alerts on failure. Covers config mistakes that tests can't see (env vars, CORS, CSP).
- [ ] **Run e2e on a schedule against `maxbranch`** (e.g. nightly), so breakage is caught before the PR into `main`, without slowing every push.
- [ ] **Preview environment for PRs.** Point the Pages preview (`maxbranch.wheredid.pages.dev`) at a separate backend and database instead of production, then run e2e against the preview URL.
- [ ] **Coverage reports.** Publish pytest and vitest coverage on PRs and track the trend; don't block on a threshold at first.
- [ ] **Docker image build in CI.** Build `backend/Dockerfile` on every PR (and optionally scan it), so the image is never first built by Render.
- [ ] **Faster CI.** Cache Playwright browsers and pip/npm, run backend and frontend jobs in parallel, and skip jobs when only docs changed (path filters).
- [ ] **Performance and accessibility budgets.** Lighthouse CI on the built site (bundle size, load time, accessibility score), as a warning first.
- [ ] **Release notes and versioning.** Tag releases on merge to `main`, and set `GIT_SHA` so the admin view shows the running commit.

## Deployment (go live)

See `docs/deploy.md` for the step-by-step runbook.

- [ ] **[YOU] MongoDB Atlas M0:** create the cluster, a database user with readWrite on `wheredid` only, and copy the `mongodb+srv://` string.
- [ ] **[YOU] Render:** create the service from the `render.yaml` Blueprint, and paste the `MONGODB_URL` and `ADMIN_TOKEN` secrets.
- [ ] **[YOU] Cloudflare Pages:** set `VITE_API_URL` to the Render URL and redeploy. The `wheredid` project already exists.
- [ ] **[YOU] UptimeRobot** (free): ping `/health` every 5 minutes so the free Render instance doesn't sleep.
- [ ] **After the first deploy:** check that `client_ip` in Render's request logs differs between visitors (if not, see `docs/deploy.md`, step 6). Watch the first daily rollover at midnight US Eastern.
- [ ] **[YOU] Install the GitHub CLI** (`brew install gh`, then `gh auth login`) so PRs and CI status can be handled from the terminal.

## Code follow-ups

- [ ] **Remove the tokenless guess path** one release after the round-token frontend is live (see `docs/round-tokens.md`, Compatibility).
- [ ] **"Close" guesses.** Return `close: true` from `/game/guess` when the wrong school is in the right conference. The UI already shows it in gold and in the share text.
- [ ] **Draft year on revealed players**, to fill the "Class of" slot on the ticket stub. Needs the per-athlete ESPN endpoint for star-tier players only (see `docs/gameplay.md`).
- [ ] **Remaining gameplay UX ideas** from `docs/gameplay.md`:
  - a player card with headshot and "QB · #15 · Chiefs" before the guess
  - a tier badge in Endless
  - "Did you know" facts on reveal
- [ ] **Global daily stats.** A `GET /game/daily-stats?date=` endpoint, so the ticket can show "62% of players solved today's".
- [ ] **No-repeat check in both directions,** if an archive of past dailies is ever added (`popularity.py` only looks backwards).
- [ ] **Shrink the screenshots** in `images/ui-pass/` (about 5 MB at 2x) if repo size matters.

## Accepted trade-offs (don't "fix" without a decision)

- **Hints are hidden only in the UI.** The API still sends them, so they can be read in developer tools.
- **A player can reach the answer** by starting a round and using up the guesses. Round tokens stop direct lookup, not this.
- **Admin logs and traces live in memory** and reset when the free Render instance restarts. Game analytics are kept in Atlas for 90 days.

## Later, maybe

- **Fully static hosting:** a daily GitHub Action writes the game data into the site, with no server or database. It's $0 and has no cold starts, but means moving game logic to the frontend and finding another home for admin analytics. See `docs/hosting.md`.

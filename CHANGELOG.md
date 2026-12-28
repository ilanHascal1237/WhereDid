# Changelog

This file lists every release of WhereDid. Each entry is one merge into `main`, and every merge into `main` deploys: Render rebuilds the API once all checks on the merge commit pass, and Cloudflare Pages rebuilds the site on the push. Newest first.

To undo a release, see [How to roll back](docs/deploy.md#how-to-roll-back). Each entry's **Revert notes** say what a revert of that release does not undo.

New releases add their entry here in the release PR itself.

## 2026-12-28 · #103 · The new admin Overview
Merge commit: `d876e28`

- Admin: the Overview tab opens with one line that says everything is working, or lists what to look at. Below it are today's players, finished Dailies, Endless and Mascot runs next to their 7-day averages, 14 days of active players, today's Daily by number of guesses, and server traffic for the last hour or 24 hours with restarts marked. Version, memory and pipeline details are folded away under Server details. (#101)
- Admin: line charts on Players & games draw a point with no neighbours as a dot, so it's no longer invisible. (#101)
- Tests: the Playwright admin spec covers the new charts, and Vitest covers the Overview's calculations, the logo, and the icon and link preview tags. (#100, #101)
- Docs: who may merge where (Claude never merges into `main`), and branch protection as it is now. (#100)

**Revert notes:** Frontend, tests and docs only: no API changes, env vars or data migrations, and nothing changes for players. A revert fully undoes it.

## 2026-12-26 · #99 · The WhereDid logo
Merge commit: `45f1a2f`

- Game: WhereDid has a logo, a map pin wearing a graduation cap. It sits beside the name in the header, and replaces the "W" as the browser tab icon and the iPhone home screen icon. Shared links now show a preview image, title and description. (#96)
- Deploy: the CSP's `img-src` no longer allows `data:`, because the old inline tab icon was the only thing using it. (#96)
- Backend/Tests: `fastapi` 0.168.3, `uvicorn` 0.58.0, a newer `python:3.15-slim` base image and `@playwright/test` 1.66.1. (#97, which combines #89, #90 and #92)
- Tests/Docs: one more test for the result bars, and `docs/architecture.md` matches the new ticket headline. (#95)

**Revert notes:** No env vars or data migrations. A revert fully undoes it, but browsers and link previews can keep showing the logo from their caches for a while.

## 2026-12-23 · #94 · A clearer result ticket
Merge commit: `945b770`

- Game: the Daily result ticket opens with a headline for how you did ("You beat 63% of players", "Everyone solved it today", "You're not the only one"), then the same bars, then a "Your record" box with your streak, best streak and Dailies solved. The repeated counts are gone from the ticket. (#93)
- Docs: brought back in step with the code. (#86)

**Revert notes:** Frontend and docs only. A revert fully undoes it.

## 2026-12-23 · #88 · Clearer labels on the result bars
Merge commit: `0b99185`

- Game: the "How everyone did today" rows say "1 guess", "2 guesses" and so on instead of just the number. (#87)

**Revert notes:** Frontend wording only. A revert fully undoes it.

## 2026-12-22 · #85 · Clearer numbers on the result ticket, always 3 Daily hints
Merge commit: `98f2999`

- Game: the result ticket says who its numbers cover: "29 opened · 8 finished · 100% solved", and how many results the "How everyone did today" bars are based on. "Tied for the best result today" is gone. (#83)
- Game/API: a player whose college has no colors, conference or mascot on record now gets a third Daily hint, the college's last letter. (#84)

**Revert notes:** Nothing stored changes, and a revert fully undoes it.

## 2026-12-22 · #82 · Player comparison from the first player
Merge commit: `c53eb1c`

- Game/API: the solve rate, "How everyone did today" and "Top X%" show from the first player instead of waiting for 10 (`DAILY_STATS_MIN_PLAYERS` now defaults to 1). Your own result is included right after you finish, and the ticket says "Just you so far today" when nobody else has. (#81)
- Tests: a race in the Stats tab's e2e test is fixed. (#81)

**Revert notes:** No env vars or data migrations. A revert brings the 10-player minimum back. To bring it back without a revert, set `DAILY_STATS_MIN_PLAYERS=10` on Render.

## 2026-12-21 · #74 · One standard Daily, how you compare with today's players, players-today count, Ole Miss and junk guesses, contrast and review fixes
Merge commit: `85ce787`

- Game/API: the Daily is one standard mode: 3 hints and 4 guesses for everyone, with no Easy, Medium or Hard. `/game/daily-challenge` ignores `difficulty` and returns `standard`; `/game/hints/{id}?difficulty=standard` gives 3 hints (`DAILY_HINTS`, `DAILY_MAX_GUESSES`). A round started at an old difficulty can still be finished. Endless and Mascot keep their difficulties. (#78)
- Game/API: after a Daily, the result ticket shows "How everyone did today": a standing line ("Better than 54% of 612 players today") and a bar per guess count plus Missed. The API writes a `daily_result` event itself when a Daily round ends (from the round token; `POST /events` refuses that type), and `GET /game/daily-stats` gains `results: {finished, solvedIn, missed}`, null below 10 finishers. (#77)
- Game/API: the Stats tab shows "Top X%" beside your streak, best streak and win rate, against today's Daily players. `daily_finish` adds four bucket indexes (never the exact numbers), and `GET /game/daily-stats` gains `buckets` (counts per bucket, null below 10 reporters). The numbers are self-reported, and the tab says so. (#76)
- Game/API: the "players today" count shows at every number from the first player; below 10 players only the solve rate is held back. (#75)
- Game/API: "players today" follows the spec. The solve rate shows only after you finish, `GET /game/daily-stats` holds back the solve rate below `DAILY_STATS_MIN_PLAYERS` (default 10), and the response has `{date, players, finished, solved, solvedRate}` with the rate taken over finishers. (#70)
- Game/API: "Mississippi" is accepted for Ole Miss (hand-kept `backend/app/services/overrides.py`, applied when a guess is checked and on new syncs), `/players/colleges` also returns `aliases`, and type-ahead matches through them. `/game/guess` and `/game/mascot/guess` answer 422 for a guess that names no known college, so it costs no guess or life. Temple falls back to "American Conference". (#72)
- Game: the four WCAG AA contrast issues are fixed with new `--palette-*-strong` and `--state-*-fill` tokens, and `KNOWN_ISSUES` in the axe scan is now empty. (#69)
- Game/Backend: fixes from the code review. Guess analytics take mode, date and difficulty from the verified round token, a past Daily always gets at least `ROUND_TTL`, one guess is in flight at a time in Endless and Mascot (no double Skip), admin polling ignores stale responses, and unused frontend helpers are removed. (#71, with a small shared round-check refactor in #65)
- Tests: e2e test for the players-today line, using a test-only `TEST_DAILY_STATS_CACHE_SECONDS` that the API refuses in production (#66). New e2e tests for junk guesses and double Skip (#71, #72), and the AI test agent's saved-trace tests (#62).
- CI: the AI reviewer can run pytest, Vitest and eslint, and the test agent no longer writes Playwright specs (#67). Both CI agents run with `--setting-sources user` so repo Claude config never reaches CI (#68).
- Docs: root `CLAUDE.md` (#67), six project subagents in `.claude/agents/` (#64), checked-in `.claude/settings.json` that blocks merges, pushes to `main` and production access for local sessions (#68), release #60 backlog sync (#63), and updated README, design system, security, testing and observability docs.

**Revert notes:** No new required env vars and no data migrations. New `daily_result` events and the `daily_finish` bucket fields use the existing `events` collection and its 90-day TTL; a revert leaves them there to age out, and the "How everyone did today" distribution only covers rounds finished after the deploy. After an API rollback, Daily rounds started on the `standard` difficulty can't be continued, because the old API doesn't know it (players see an error and can start the next day normally). Optional: `DAILY_STATS_MIN_PLAYERS` (default 10). `TEST_DAILY_STATS_CACHE_SECONDS` is test-only and must never be set on Render. No one-off scripts to run. The Ole Miss alias and the Temple fallback are applied at read and guess time, so nothing stored changes, and a code revert fully undoes them (new syncs after the release may store Temple's fallback conference, which is harmless). Players-today counting reads the existing `events` data, so reverting #70 restores the old counts. A revert of #71 does not fix events already logged with the old guessed mode or difficulty, which stay in `events` until they age out. Revert the frontend and API together: the old site against the new `daily-stats` shape hides the line, and the new site against the old API has no aliases.

## 2026-12-18 · #60 · Saved traces, AI test agent on Haiku, docs refresh
Merge commit: `8019a06`

- Admin/Observability: error, slow (500 ms or more) and background-job traces are saved to a new `traces` collection in MongoDB, so they survive restarts and deploys. Admin > Traces > Saved shows them. Each saved trace expires after 14 days, and saving is capped at 300 an hour and 20,000 stored (about 40 MB at most of Atlas M0's 512 MB). A full queue, a cap or a Mongo outage drops traces without affecting requests. Optional tuning: `TRACE_PERSIST_ENABLED`, `TRACE_PERSIST_SLOW_MS`, `TRACE_PERSIST_TTL_DAYS`, `TRACE_PERSIST_MAX_PER_HOUR`, `TRACE_PERSIST_MAX_STORED`. (#58)
- CI: the AI test agent (`ai-tests.yml`) runs on Haiku 5.5. (#59)
- Docs: docs and diagrams brought up to date with the code (#57), and release #55's changelog entry numbered with its merge commit, plus the 2026-12-18 college-color rewrite recorded in the backlog (#56).

**Revert notes:** No required env vars or data migrations. The `traces` collection and its indexes are created on the first save. Reverting #58 leaves the collection behind; it empties itself within 14 days through its TTL index, or can be dropped.

## 2026-12-18 · #55 · Daily player count, real rollover e2e test, color fixes
Merge commit: `1f37cef`

- Game/API: the Daily screen and result ticket show how many people played today's Daily and what share solved it ("1,204 players today · 62% solved"). New public `GET /game/daily-stats?date=` returns `{date, players, solved}`, counted from the existing anonymous `events` data, cached for 60 s on the server and rate-limited like `/game/daily-challenge`. (#51)
- Backend: official color names for Kansas ("Crimson and Blue"), NJIT ("Red and White") and Loyola Maryland ("Green and Gray"). (#50)
- Admin: the sparkline end dot is no longer cut off at the chart edge. (#50)
- Tests: the e2e streak test plays a real day rollover. A test-only `ALLOW_TEST_GAME_DATE` flag lets a request set the API's game date with `X-Test-Game-Date`; the API refuses to start with it in production or on Render. (#52)
- Docs: the gated Pages deploy is recorded as set up, and the release #49 changelog entry gets its merge commit. (#53, #54)
- Deploy: first release deployed to Pages only by the deploy hook, after the checks pass (automatic production deploys were turned off on 2026-12-18).

**Revert notes:** No new env vars. After deploy, run `backend/scripts/recolor_colleges.py` from `backend/` against production (dry run first, keep its output in `~/Backups/WhereDid/`), then `--write`, then restart the API, to rewrite the stored hints for the 3 colleges in #50. Reverting the code doesn't restore the old names in the database. Reverting #51 only removes the count; it stores nothing new.

## 2026-12-18 · #49 · Docker image check, gated Pages deploy, Stats streak fix, Vitest 5
Merge commit: `79da36e`

- CI: `.github/workflows/docker.yml` builds `backend/Dockerfile` on every push and PR to `main` and `maxbranch`, starts it the way Render does and checks `/health`. `Docker image (build)` is a required check; `Docker image (scan)` runs Trivy and only reports (first run: 3 HIGH, 0 CRITICAL, all in the `python:3.15-slim` base image). (#45)
- CI/Deploy: `.github/workflows/pages-deploy.yml` calls a Cloudflare Pages deploy hook once every required check on a `main` commit has passed, the same rule as Render's `checksPass`. Until the `PAGES_DEPLOY_HOOK_URL` secret exists it only prints a notice, and Pages keeps deploying every push. The dashboard steps are in `docs/deploy.md` ("Gated production deploys"). (#46, #48)
- Game: the stats dialog shows the right streak when opened from Endless or Mascot after a missed day. It asks `/ready` for the server's game date (remembered for the day) and shows a placeholder until it answers. (#47, #48)
- Tests: unit tests for the server-date cache and `dailyStatsAsOf`, and a Playwright test for the streak after a missed day (#47). Unit tests for `getGameDate`, written by the AI test agent (#49).
- Build: Vitest 4.1.12 → 5.1.2 (dev dependency only). (#37)
- Docs: README, CI, deploy, security and backlog docs updated for the above. (#48)

**Revert notes:** Code only; no data or settings changes. `pages-deploy.yml` runs from the default branch (`maxbranch`), so reverting this release on `main` does not stop it; if the deploy hook and Branch control steps are done by then, turn automatic production deploys back on in Cloudflare first, or the site stops deploying. `Docker image (build)` is a required check on `main` and `maxbranch`: a revert that removes `docker.yml` can't merge until it's taken out of the branch protection rules.

## 2026-12-17 · #44 · Python dependency hashes, post-deploy smoke test, changelog
Merge commit: `8174d80`

- Security/Build: Python dependencies are locked with hashes. `backend/requirements*.in` list the direct dependencies, and `requirements*.txt` are `pip-compile --generate-hashes` locks of every package, including transitive ones, resolved for Python 3.15. The Dockerfile and CI install with `--require-hashes`. The OTel SDK and exporter move from 1.46.1 to 1.46.2 (optional trace export only). (#42)
- CI: a post-deploy smoke test (`.github/workflows/smoke.yml`) runs after each Render deploy, daily at 13:37 UTC and by hand. It checks `/health`, `/ready`, CORS, the security headers, the live `version.json` and a real Daily load in Chromium, and opens a GitHub issue on failure. (#43)
- Site: the build publishes `version.json` with the commit it was built from. (#43)
- Docs: `CHANGELOG.md`, the "How to roll back" guide in `docs/deploy.md`, and docs and diagrams synced with the 2026-12-16 changes. (#41)

**Revert notes:** Code only. This is the first Render build with `--require-hashes`; if it fails, the previous deploy keeps serving, so fix forward. Reverting #42 goes back to unhashed installs, and reverting #43 removes the smoke test, but any open "Production smoke test is failing" issue stays open and has to be closed by hand.

## 2026-12-16 · #40 · Color overrides for Stephen F. Austin, Lehigh and UMass
Merge commit: `b43eb07`

- Backend: official-name color overrides for Stephen F. Austin ("Purple and White"), Lehigh ("Brown and White") and UMass ("Maroon and White"). The color rules from #38 read them as Royal Blue, Maroon and Crimson. (#39)
- Tests: unit tests for `backend/scripts/recolor_colleges.py`, written by the AI test agent. (#39)
- Docs: the backlog records the production color rewrite and what's left. (#39)

**Revert notes:** Alongside the deploy, `backend/scripts/recolor_colleges.py --write` rewrote `college_colors` in production for 3 colleges / 6 players. The old values are in `~/Backups/WhereDid/college-colors-before-overrides-2026-12-16.txt`. Reverting the code does not restore the old names in the database. The next ESPN sync recomputes colors for current-roster players with whatever code is deployed then. After any change to stored colors, restart the API so mascot mode reloads its cached college list.

## 2026-12-16 · #38 · College-color hints fix, streak e2e tests, CI image mirror
Merge commit: `6d90f3f`

- Game/Backend: college-color hints are named correctly. New `backend/app/services/colors.py`: near-blacks read as Black, other colors are matched in OKLab, and official names (Iowa "Black and Gold", Iowa State "Cardinal and Gold", ...) take priority. (#34)
- Backend: new `backend/scripts/recolor_colleges.py` rewrites stored hints. It's a dry run unless given `--write`. (#34)
- Game: the stats dialog no longer shows an old streak after a missed day, and with storage blocked the badge no longer shows a streak the share text doesn't. (#35)
- Tests: 7 Playwright tests that Daily streaks persist, on desktop and mobile. (#35)
- CI: the e2e Mongo image comes from `public.ecr.aws` instead of Docker Hub (rate limits), and Dependabot updates are grouped. (#36)
- Docs: `docs/testing.md` explains how to read a CI failure before re-running. (#36)

**Revert notes:** Alongside the deploy, `backend/scripts/recolor_colleges.py --write` rewrote `college_colors` in production for 97 colleges / 957 players. The old values are in `~/Backups/WhereDid/college-colors-before-recolor-2026-12-16.txt`. Reverting the code does not restore the old names in the database, and the next ESPN sync recomputes colors for current-roster players with whatever code is deployed then. Restoring the old names means writing them back from that file, then restarting the API. If you revert this, revert #40 first (it builds on `colors.py`).

## 2026-12-16 · #33 · Backlog updates
Merge commit: `bd91499`

- Docs: in `docs/backlog.md`, the players-today stat moves to the top of P2 (#32), and the release-notes item grows into a changelog, tags and revert guide.

**Revert notes:** Code only; a plain revert is safe.

## 2026-12-16 · #31 · Close the daily-answer leak
Merge commit: `d13a940`

- Security/API: both guess endpoints now require a round token. A missing token gets a 403, the same as an invalid one. `?used=` is removed from `/game/daily-challenge`. Before this, a script could get the daily answer in two requests (`?used=10`, then one wrong guess) and make uncounted guesses without a token. (#30)
- Game: the frontend drops its tokenless fallbacks. A mid-game reload resumes as before; an unfinished save from before round tokens existed starts fresh. (#30)
- Docs: the backlog records that Render waits for every check before deploying, verified on #28. (#29)

**Revert notes:** Do not revert this. Reverting it reopens the daily-answer leak and tokenless guessing. If something breaks, fix forward. No data or settings changes.

## 2026-12-16 · #28 · Admin charts fix, AI review-and-fix agents, CI diagrams
Merge commit: `c3a3a1c`

- Admin: the charts in the admin view draw again. They were blank because the admin CSS used color names the design-token change had removed. Adds a unit test for undefined color names and an e2e check that the charts draw. (#24)
- CI: Playwright e2e also runs on PRs into `maxbranch` and on every push to it, and the integration-branch flow is documented. (#25)
- CI: AI review-and-fix agent and AI test agent on PRs into `main`. They run once when a PR opens; the `ai-review` label runs them again. Fixes go to an `ai-fix/...` branch. See `docs/ci-agents.md`. (#23, #26)
- Docs: `docs/ci.md` with CI diagrams, and corrections to the existing diagrams. (#27)
- No backend changes.

**Revert notes:** Settings outside git that a revert does not undo: the `ANTHROPIC_API_KEY` Actions secret and the `ai-review` label (both added 2026-12-16), and `maxbranch` branch protection, set in GitHub settings on 2026-12-16 to match `main` (required checks: pytest, lint + build, CodeQL, Playwright; a PR is required, with 0 approvals; admins exempt). If you revert #25, `maxbranch` protection still requires the Playwright check, which would then never run on `maxbranch` PRs; remove it from the protection rule too. To just stop the AI agents, disable the AI review workflow or delete the secret instead of reverting.

## 2026-12-16 · #22 · Refresh docs and README screenshots
Merge commit: `565c35f`

- Docs: README, diagrams, hosting, deploy, security, backups, data-migration, observability, testing, gameplay, design-system and both `.env.example` files updated to match the live app.
- Dev tooling: `npm run screenshots` regenerates the README images with Playwright; new dark-theme and stats shots.

**Revert notes:** Code only; a plain revert is safe. The app itself doesn't change.

## 2026-12-16 · #21 · Narrow the CSP to the API origin, add a game link to shared results
Merge commit: `efefb2d`

- Security: CSP `connect-src` in `frontend/public/_headers` narrowed from `https://*.onrender.com` to `https://wheredid-api.onrender.com`, so injected script can't send data (such as the admin token) to another Render app.
- Build: a Cloudflare Pages build (`CF_PAGES=1`) fails if the origin of `VITE_API_URL` isn't in `connect-src`.
- Game: the Daily share text ends with the site's address, so whoever receives it can play.
- Housekeeping: backlog reordered by priority; `.gitignore` covers `tsc -b` outputs.

**Revert notes:** Code only; a plain revert is safe, but it widens the CSP back to any `*.onrender.com` app. If the API URL changes, `connect-src` and `VITE_API_URL` must change in the same PR, or the Pages build fails (that guard goes away if this is reverted, and a mismatch would then deploy a site whose API calls are all blocked).

## 2026-12-16 · #20 · Dependency upgrades, scaling docs and post-launch records
Merge commit: `92b2a86`

- Frontend: React 19, Vite 8 (with vitest 4), ESLint 10 with flat config (`frontend/eslint.config.js` replaces `.eslintrc.cjs`), `@playwright/test` 1.66.0. (#7, #8, #10, #17)
- Backend: base image `python:3.15-slim` (CI and e2e on Python 3.15), opentelemetry-sdk and OTLP exporter 1.46.1. (#4, #14)
- CI: GitHub Actions checkout, setup-node, setup-python, cache and upload-artifact upgraded. (#11, #12, #13, #15, #16)
- Docs: "When to scale up" in `docs/hosting.md`, new `docs/deployment-architecture.md`, scaling items in the backlog.
- Docs: records of the post-launch setup (UptimeRobot monitors, `main` branch protection, Keychain backups of Render secrets, a backup restore test).

**Revert notes:** Code only; a revert is safe in that no data or env vars changed, but it downgrades every dependency at once, including the Python base image. Prefer reverting a single upgrade. Vite 8 needs Node 20.19+ on Cloudflare Pages (`NODE_VERSION=20`). The UptimeRobot monitors and `main` branch protection were set up outside git and stay in place after a revert.

## 2026-12-15 · #19 · HEAD health checks, gated Render deploys, build check, backups
Merge commit: `205150b`

- Backend/API: `/` and `/health` answer HEAD requests, so UptimeRobot HTTP monitors work (they got 405 before).
- Deploy: `render.yaml` sets `autoDeployTrigger: checksPass`, so Render deploys a `main` commit only after its GitHub checks pass.
- Build: a production frontend build fails if `VITE_API_URL` is missing or isn't an http(s) URL.
- Ops: `backend/scripts/backup_db.sh` (mongodump to `~/Backups/WhereDid`, keeps 12) and `docs/backups.md`.
- Docs: `docs/data-migration.md`, the deploy runbook matched to the real go-live.
- Tests: e2e option clicks wait until the option is selected (flake fix).

**Revert notes:** Cloudflare Pages got `VITE_API_URL` and `NODE_VERSION=20` for Production and Preview on 2026-12-15, set in the dashboard; leave them. Reverting removes `autoDeployTrigger: checksPass`, so Render would deploy `main` commits without waiting for checks, and the HEAD fix, so UptimeRobot monitors would start failing with 405.

## 2026-12-15 · #18 · Go-live: hardening, observability, Render deploy, game UI rework
Merge commit: `517d4e5`

The first production release (66 commits). There were no releases into `main` before it.

- Deploy: `render.yaml` (Render free tier), `backend/Dockerfile`, Cloudflare Pages security headers with a strict CSP.
- Backend/API: config from env vars, structured logging, readiness check, rate limiting, signed round tokens for answer reveals, DoS and brute-force hardening, Mongo index retry, ESPN sync hardening and player retirement, popularity-tiered player picks.
- Admin: in-process request metrics, logs and traces, shown in an owner-only admin view at `#admin`.
- Game: design tokens and dark theme, game UI rework (feedback, loading and error states, accessibility), Daily fixes (server day and reset time, streaks, stale loads), hints hidden until requested.
- CI: pytest, lint and build, Playwright e2e on PRs into `main`, actions pinned to SHAs, dependency audits, CodeQL, Dependabot.
- Docs: deploy runbook, threat model, design system, gameplay, round tokens, backlog.

**Revert notes:** Don't revert this; it is the whole production app. Fix forward or roll back a later release instead. Set up outside git at go-live: MongoDB Atlas, the Render service and its secrets (env vars in the Render dashboard, backed up in Keychain), the Cloudflare Pages project and its env vars.

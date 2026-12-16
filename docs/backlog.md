# Backlog

Outstanding work that isn't done yet, so it isn't lost between sessions. When you finish an item, delete it here in the same PR. When you find new follow-up work, add it here instead of leaving it in a chat or a PR comment.

**Ordered by priority, then urgency. Security comes first.** Work from the top down. Within a tier, items higher up go first. Put new items in the tier where they belong, not at the end.

Items marked **[YOU]** need the owner (accounts, secrets, dashboards). Everything else can be done in code.

_Last updated: 2026-12-15._

## Current state

- **Production:** API https://wheredid-api.onrender.com and site https://wheredid.pages.dev, both deploying from `main`. **Anything merged into `main` deploys.** Pages has `VITE_API_URL` and `NODE_VERSION=20` for Production and Preview, and both were verified loading the daily on 2026-12-15.
- **Deploy gates:** `main` is protected. Merging needs a PR with `Backend (pytest)`, `Frontend (lint + build)`, `Analyze (python)`, `Analyze (javascript-typescript)` and `Playwright (Chromium)` green, and force-pushes and deletion are blocked (admins can bypass in an emergency). The audit jobs stay optional so a new upstream advisory doesn't block every merge. Render deploys only after checks pass (`autoDeployTrigger: checksPass`; the dashboard shows "After CI checks pass"). Pages still builds on every push.
- **CI:** every push and PR to `main` and `maxbranch` runs `ci.yml` (pytest, lint, vitest, build, pip-audit, npm audit) and CodeQL. Playwright (`e2e.yml`) runs on PRs into `main` and by hand.
- **Monitoring:** UptimeRobot checks `/health` with an HTTP(s) monitor every 5 minutes (also the keep-alive), and `/ready` with a Keyword monitor every 30 minutes that emails when `"status":"ready"` is missing (`/ready` answers HEAD with 405).
- **Secrets:** `MONGODB_URL`, `ADMIN_TOKEN`, `ROUND_TOKEN_SECRET` and `ANALYTICS_SALT` are in Render and in the Keychain. See `docs/data-migration.md` for a host change.
- **Backups:** read-only Atlas user `wheredid-backup`, its URI in the Keychain (`wheredid-mongodb-backup`), and a first backup in `~/Backups/WhereDid` that test-restored with matching counts. Run by hand for now (`backend/scripts/backup_db.sh`).
- **Done from the security checklist:** secret scanning and push protection on, read-only Actions permissions by default, Atlas app user limited to `readWrite@wheredid`, `ADMIN_TOKEN` of at least 32 characters (production won't start otherwise), spoofed `CF-Connecting-IP` rejected, `/docs` and `/openapi.json` return 404, HSTS and CSP headers present, and no console errors while loading the daily (all verified 2026-12-15).

## P0: now (security and launch-critical)

- [ ] **Remove the tokenless guess path and the `used` query param** on `/game/daily-challenge` (see `docs/round-tokens.md`, Compatibility). Today they let a script reach the answer in two requests. The plan was to wait one release after the round-token frontend went live, so old saved games could migrate. The site only started reaching the API on 2026-12-15, so there are effectively no old saves to protect. Do it in the next release.
- [ ] **[YOU] Confirm Render waits for checks.** Evidence so far suggests it does: PR #22 (`565c35f`) merged at 02:56:54 UTC on 2026-12-16, its last check (CodeQL JavaScript) finished at 02:58:07, and the API process started at 02:58:32, 25 seconds later, not at merge time. Confirm with the deploy's start time in Render > `wheredid-api` > **Events**. (The #19 merge deployed about 40 seconds in, before its checks finished.)
- [ ] **Production smoke test** (`docs/deploy.md`, step 8). Already verified on 2026-12-15:
  - the API: `/health` (GET and HEAD) and `/ready` return 200, and CORS allows `https://wheredid.pages.dev`
  - the site: it loads today's daily in headless Chromium, every API call goes to Render with a 2xx, and there are no console errors. The bundle's `127.0.0.1:8000` string is only the unused local-dev fallback.

  Still to do:
  - a full Daily round works, and the copied result ends with `https://wheredid.pages.dev` (after the share-link release)
  - Endless and Mascot work, and so does a phone

  Record the results here.
- [ ] **Watch the first daily rollover** at midnight US Eastern, and the first weekly ESPN sync in the admin view.

## P1: soon (security hardening and reliability)

- [ ] **[YOU] Turn on Dependabot alerts** (GitHub > Settings > Code security). They're free and only notify; this was deferred on 2026-12-15. Dependabot *security updates* (auto-PRs) can stay off, because the weekly version-update PRs already target `maxbranch`.
- [ ] **Lock Python dependencies with hashes,** e.g. `pip-compile --generate-hashes`. Today only direct dependencies are pinned, so a compromised transitive release could be installed in the next image build.
- [ ] **Docker image build and scan in CI.** Build `backend/Dockerfile` on every PR and scan it (e.g. Trivy), so the image is never first built by Render and base-image CVEs show up in review.
- [ ] **Post-deploy smoke test in CI.** After Render and Pages deploy, a workflow hits `https://wheredid.pages.dev`, the API's `/health` and `/ready`, and loads today's daily, then alerts on failure. It covers config mistakes that tests can't see (env vars, CORS, CSP).
- [ ] **Gate the Pages deploy on CI too.** Render already waits for checks. Pages has no equivalent setting, so deploying the frontend from a workflow step after CI passes (`wrangler pages deploy`, with an API token secret) would replace its own Git integration.
- [ ] **Bug: wrong college-color hints.** Seen live on 2026-12-15: Keegan Murray's hint said Iowa is "Dark Green and Yellow" (it's black and gold). The cause is `_color_name()` in `backend/app/services/espn.py`, which picks the nearest of 19 named colors by plain RGB distance. ESPN's near-black `#231f20` is closer to "Dark Green" `(0,70,40)` than to "Black" `(0,0,0)`. An audit of all 257 colleges in production found the same "Dark Green" mislabel on six:
  - **Georgia** (`#2c2a29`)
  - **Iowa**, **New Mexico State** and **Southern Miss** (`#231f20`)
  - **Wake Forest** (`#2c2a29`)
  - **Wichita State** (`#27251f`)

  Gold colors also come out as "Yellow" (Iowa, Iowa State "Crimson and Yellow", for cardinal and gold). The fix:
  - classify very dark colors (low lightness) as Black, and match the rest in a perceptual space (e.g. CIELAB/ΔE or hue, saturation and lightness) instead of raw RGB
  - add an override table for schools whose official names differ from the nearest color (black and gold, cardinal and gold…), checked first
  - add a unit test with real ESPN hex values (Iowa, Georgia, Wake Forest, Michigan State's real dark green `#173f35`, Texas burnt orange, and so on)
  - re-sync, or run a one-off update of `college_colors` in production, then re-run the audit (every college's hex against its name) and review the list by eye. Today's stored values stay wrong until then.
- [ ] **End-to-end tests that streaks persist.** Streaks live only in each player's `localStorage`, so a regression silently wipes them, and that's the main reason people come back. The unit tests in `stats.test.ts` cover the streak logic, but the e2e suite only checks one win (`daily.spec.ts`, stats dialog). Add Playwright tests that seed `localStorage` with earlier days (`page.addInitScript`) and check:
  - yesterday's win plus today's win shows a 2-day streak, on the ticket, in the stats dialog and in the share text
  - the streak and the finished ticket survive a reload and a new tab
  - a missed day resets the streak to 0 but keeps the best streak
  - a loss today ends the streak
  - after the midnight-Eastern rollover the streak is still live, and it shows as 0 a day later (use `page.clock` with the API's `GAME_TZ` date)
  - saved games in the old format still load (see `services/daily.ts`)
  - with `localStorage` blocked, the game still plays and shows no streak, without crashing
- [ ] **[YOU] Schedule weekly backups with launchd** (`docs/backups.md`, "Schedule it"). Postponed on 2026-12-15. Until then, run `backend/scripts/backup_db.sh` by hand every week or two, because `daily_challenges` and `events` can't be rebuilt.

## P2: next (accessibility, testing, player-facing features)

- [ ] **Color contrast below WCAG AA (4.5:1),** found by the axe scan in the e2e suite. Each needs a palette decision, so show the proposed colors before changing anything. They're tracked in `KNOWN_ISSUES` in `frontend/e2e/a11y.spec.ts`, and any *new* violation still fails the test. Remove entries there as they're fixed.
  - Wrong-guess rows: cream on brick `#c1453a` (4.3:1; the "Wrong" label at 90% opacity is 3.7:1).
  - "Correct" label on grass `#3f9d5d` (3.0:1).
  - `.locked-note` ("Difficulty is locked…") in `--text-faint` (2.6:1 light, 3.9:1 dark).
  - Hint rung numbers in the light theme (4.48:1).
- [ ] **Dark-theme logo contrast.** Dark college logos (Iowa's black Hawkeye, for one) almost disappear on the dark-green result ticket; see `images/daily-mode-dark.png`. A light backing circle or drop shadow behind the logo in dark mode would fix it.
- [ ] **Bug: admin charts are empty.** Seen on 2026-12-16 on the live admin Overview (`565c35f`). "Requests per minute · last hour", "Avg latency · last hour", "Requests per 30 min · last 24 h" and "Active players · last 14 days" draw nothing but a dot at the right edge, while the tiles above show real traffic (82 requests in 5 minutes, 9 active players). Suspect `useWidth()` in `frontend/src/pages/admin/charts.tsx`: it measures the container once in a `useEffect` with `[]` deps, so a chart that mounts before layout or before its data arrives may never get a usable width. The single right-edge dot suggests only the last point is placed. Also rule out:
  - the shape of the admin metrics API's series (nulls, or a single bucket)
  - CSS, such as an undefined stroke color variable or zero-height containers
  - the React 19 upgrade (`tsc -b` reported `RefObject` type errors in this file against stale React 18 types)

  Reproduce it with a test that loads `#admin` with seeded traffic and checks that each chart's SVG has a polyline or path with more than one point. Then fix it, and add that test to the e2e suite.
- [ ] **Add the admin pages to the axe scan.**
- [ ] **Cover what e2e can't reach yet:**
  - the copy-result fallback textarea (when the clipboard is blocked)
  - a real 503 from an empty database (currently mocked)
  - analytics events posted to the real API (currently recorded in the browser)
- [ ] **Show how many people played today** (and, from the same data, "62% solved it"). A public `GET /game/daily-stats?date=` that returns `{players, solved}` for one date, shown on the Daily screen and the result ticket ("1,204 players today · 62% solved").
  - Count distinct anonymous player hashes (`c` in `events`, already salted per day) on Daily start and finish events. No new tracking, and no per-player data in the response.
  - Cache the result for about a minute, so the endpoint isn't a free database query on every page load. Rate-limit it like the other game routes, and only allow today and past dates.
  - Tests: aggregation unit tests (duplicates from one player, several difficulties, empty day), an API test for the response shape, caching and date validation, and an e2e test that the count appears and goes up after a new player finishes.
- [ ] **Native share sheet on phones.** The Daily share text now ends with the site link. On touch devices, "Copy result" could call `navigator.share` to open the phone's share sheet (Messages, WhatsApp…), keeping the clipboard copy on desktop and as the fallback.
- [ ] **"Close" guesses.** Return `close: true` from `/game/guess` when the wrong school is in the right conference. The UI already shows it in gold and in the share text.
- [ ] **AI review and test agents in CI.** Two new stages on PRs from `maxbranch` into `main`, before a human merges:
  1. **Code review agent.** It reviews the PR diff for bugs, security problems and broken repo conventions, posts its findings as review comments, and pushes fixes as **separate commits on `maxbranch`**, each explaining what it fixed. Example: the Claude Code GitHub Action (`anthropics/claude-code-action`) with a review prompt.
  2. **Test agent,** running after the review stage. It writes or extends tests for the changed code (unit, API, and e2e where the UI changed), then runs the full regression suite: pytest, vitest, Playwright, and the axe scan. The PR can't merge unless everything passes, so it becomes a required check in branch protection.

  Security guardrails, since this is a public repo and a code-changing agent is a new attack surface:
  - run only on PRs from branches in this repo, never on forks (no `pull_request_target` with untrusted code)
  - least-privilege workflow token: `contents: write` and `pull-requests: write` on the PR branch only
  - never let it touch `main`, deploy, or read production secrets (the API key goes in an Actions secret scoped to these jobs)
  - treat PR text, issues and code comments as untrusted input, because they can contain prompt injection
  - its commits go through the same required checks and a human merge as any other. It can't approve or merge its own changes, and branch protection stays as it is.
  - cap its runtime and cost per run, and make it easy to turn off with a repo variable

  Start with review comments only. Turn on automatic fix commits once its findings have proved accurate on a few PRs.
- [ ] **Run e2e on a schedule against `maxbranch`** (e.g. nightly), so breakage is caught before the PR into `main`, without slowing every push.
- [ ] **Turn on the React Compiler lint rules** from `eslint-plugin-react-hooks` 7 (`refs`, `set-state-in-effect`, `purity`). The ESLint 10 upgrade (2026-12-15) kept only the two hooks rules used before. The full preset flags 12 spots (latest-callback refs set during render, setState at the start of effects) in `App.tsx`, `CollegeInput.tsx`, `ErrorState.tsx`, `StreakGame.tsx`, `GamePage.tsx`, `admin/LogsTab.tsx` and `admin/hooks.ts`. They're style, not bugs, but fixing them changes hook behaviour, so do it in its own PR.

## P3: later (nice to have)

- [ ] **Preview environment for PRs.** Point the Pages preview (`maxbranch.wheredid.pages.dev`) at a separate backend and database instead of production, then run e2e against the preview URL.
- [ ] **Draft year on revealed players**, to fill the "Class of" slot on the ticket stub. Needs the per-athlete ESPN endpoint for star-tier players only (see `docs/gameplay.md`).
- [ ] **Remaining gameplay UX ideas** from `docs/gameplay.md`:
  - a player card with headshot and "QB · #15 · Chiefs" before the guess
  - a tier badge in Endless
  - "Did you know" facts on reveal
- [ ] **Coverage reports.** Publish pytest and vitest coverage on PRs and track the trend; don't block on a threshold at first.
- [ ] **Faster CI.** Cache Playwright browsers and pip/npm, run backend and frontend jobs in parallel, and skip jobs when only docs changed (path filters).
- [ ] **Performance and accessibility budgets.** Lighthouse CI on the built site (bundle size, load time, accessibility score), as a warning first.
- [ ] **Release notes and versioning.** Tag releases on merge to `main`. (The admin view already shows the running commit on Render, which sets `RENDER_GIT_COMMIT`; `GIT_SHA` is only needed on other hosts.)
- [ ] **No-repeat check in both directions,** if an archive of past dailies is ever added (`popularity.py` only looks backwards).
- [ ] **[YOU] Repair the local dev setup.** `backend/venv` is broken (built for Python 3.13; `pydantic_core` won't import), so local pytest and e2e need another Python (`E2E_PYTHON=...`). Rebuild it with the Python version in `backend/Dockerfile`. The shell's default `node` is 20.11, but the tooling needs 20.19+ (`nvm use 20.20.2`).
- [ ] **Shrink the screenshots** in `images/ui-pass/` (about 5 MB at 2x) if repo size matters.
- [ ] **Refresh the README screenshots after UI changes** with `cd frontend && npm run screenshots` (see `docs/testing.md`, Screenshots). They show the real daily player, so commit them after that day's rollover to avoid spoiling the answer.

## When triggered (scaling and paid plans)

Start each item only when its trigger appears. The architecture review (2026-12-15, "When to scale up" in `docs/hosting.md`) found the stack right for 1K daily players and able to reach 50–100K without a redesign.

- [ ] **[YOU] Upgrade Render to Starter (~$7/month) once there are real users.** The free instance depends on the UptimeRobot keep-alive, restarts often (wiping rate limits, admin logs and traces), and has 0.1 CPU for the morning burst. Starter never sleeps and has 0.5 CPU. Change `plan: free` to `plan: starter` in `render.yaml` in the same PR.
- [ ] **Size the analytics caps to traffic.** Trigger: daily players pass about 2K, or the admin view shows events dropped. `ANALYTICS_MAX_EVENTS_PER_DAY` (50K default) is reached at roughly 2–5K daily players. On M0 the real limit is storage (`ANALYTICS_MAX_STORED_EVENTS`, 1M, about 200 MB), so sample guess events, shorten `ANALYTICS_GUESS_TTL_DAYS`, or move to Atlas Flex before raising the caps.
- [ ] **Phase 1: in-memory player and daily cache.** Trigger: about 5–10K daily players, or Atlas M0 nearing about 100 ops/s. Hold active players and colleges in memory, refreshed after each sync and on a TTL, and cache each date's daily pick. Today each daily-challenge request does 2 uncached reads (`GameService.get_daily_challenge`).
- [ ] **Phase 2: prepare for several instances.** Trigger: about 25K daily players, or Starter CPU steadily above 70%.
  - move the ESPN sync to a Render Cron Job (`scripts/sync_players.py`) and set `AUTO_SYNC=false` on web instances
  - move rate limiting to Cloudflare WAF rules on a custom API domain (Redis only if per-player limits are still needed)
  - replace sync-triggered cache invalidation (`invalidate_college_cache`) with a TTL or version check
  - decide whether admin logs and traces stay per instance or go out through `app/observability/otel.py`
  - then drop the one-worker rule (Dockerfile `CMD`, README) and run 2–3 instances
- [ ] **[YOU] Atlas Flex, then M10.** Flex (~$8–30/month) when M0's ops/s or 512 MB becomes the limit; M10 (~$57/month) when backups and an SLA matter.

## Last: deferred by the owner

- [ ] **[YOU] 2FA on GitHub, Render, Cloudflare, Atlas and UptimeRobot** (an authenticator app or a passkey, not SMS; keep the recovery codes). The owner put this last on 2026-12-15. Be aware that it's the highest-impact security control there is: a stolen GitHub or Render login bypasses branch protection, CI gates and every other control in `docs/security.md`. Each account takes about 5 minutes.

## Accepted trade-offs (don't "fix" without a decision)

- **Hints are hidden only in the UI.** The API still sends them, so they can be read in developer tools.
- **A player can reach the answer** by starting a round and using up the guesses. Round tokens stop direct lookup, not this.
- **Anyone can lock the admin view (not the game) for a few minutes** by sending bad tokens. That's the price of the global cap that stops password guessing from many IPs.
- **Rate limits live in memory** and reset when the server restarts. A large botnet can still overwhelm a free instance; that needs a paid edge or WAF.
- **Admin logs and traces live in memory** and reset when the free Render instance restarts. Game analytics are kept in Atlas for 90 days.

## Later, maybe

- **Fully static hosting:** a daily GitHub Action writes the game data into the site, with no server or database. It's $0 and has no cold starts, but means moving game logic to the frontend and finding another home for admin analytics. See `docs/hosting.md`.

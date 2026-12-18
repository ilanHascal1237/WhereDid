# Backlog

Outstanding work that isn't done yet, so it isn't lost between sessions. When you finish an item, delete it here in the same PR. When you find new follow-up work, add it here instead of leaving it in a chat or a PR comment.

**Ordered by priority, then urgency. Security comes first.** Work from the top down. Within a tier, items higher up go first. Put new items in the tier where they belong, not at the end.

Items marked **[YOU]** need the owner (accounts, secrets, dashboards). Everything else can be done in code.

_Last updated: 2026-12-17._

## Current state

- **Production:** API https://wheredid-api.onrender.com and site https://wheredid.pages.dev, both deploying from `main`. **Anything merged into `main` deploys.** Pages has `VITE_API_URL` and `NODE_VERSION=20` for Production and Preview, and both were verified loading the daily on 2026-12-15.
- **Deploy gates:** `main` is protected. Merging needs a PR with `Backend (pytest)`, `Frontend (lint + build)`, `Analyze (python)`, `Analyze (javascript-typescript)`, `Playwright (Chromium)` and `Docker image (build)` green, and force-pushes and deletion are blocked (admins can bypass in an emergency). `maxbranch`, the integration branch, has the same protection, so feature PRs into it need the same checks. The audit jobs stay optional so a new upstream advisory doesn't block every merge, but a failed audit on the `main` commit still holds back both deploys. Render deploys only after checks pass (`autoDeployTrigger: checksPass`; the dashboard shows "After CI checks pass"). Verified on release #28 (`c3a3a1c`, 2026-12-16): merged at 18:40:37 UTC, last check finished at 18:41:48, and Render's GitHub deployment was created at 18:41:54 and was live at 18:42:20, with no downtime. Pages is held back the same way: automatic production deploys are off, and `pages-deploy.yml` calls a deploy hook once the checks pass (set up 2026-12-18 with release #49).
- **CI:** every push and PR to `main` and `maxbranch` runs `ci.yml` (pytest, lint, vitest, build, pip-audit, npm audit) and CodeQL, and `docker.yml` builds the backend image, starts it like Render does and scans it with Trivy (report only). Playwright (`e2e.yml`) runs on PRs into `main` and `maxbranch`, on every push to `maxbranch`, and by hand. On same-repo PRs into `main` (once per PR, or again with the `ai-review` label), `ai-review.yml` runs an AI review-and-fix agent that pushes its fixes to an `ai-fix/...` branch for the owner to merge. When code changed, an AI test agent follows, and its tests run through the same `ci.yml` and `e2e.yml` jobs (see `docs/ci-agents.md`). After each Render deploy of `main`, and daily, `smoke.yml` checks the live site and API read-only and opens a "Production smoke test is failing" issue on failure (`docs/ci.md`, section 5).
- **Releases:** each merge into `main` gets an entry in `CHANGELOG.md` with revert notes, written in the release PR. Rolling back is described in `docs/deploy.md` ("How to roll back").
- **Monitoring:** UptimeRobot checks `/health` with an HTTP(s) monitor every 5 minutes (also the keep-alive), and `/ready` with a Keyword monitor every 30 minutes that emails when `"status":"ready"` is missing (`/ready` answers HEAD with 405).
- **Secrets:** `MONGODB_URL`, `ADMIN_TOKEN`, `ROUND_TOKEN_SECRET` and `ANALYTICS_SALT` are in Render and in the Keychain. See `docs/data-migration.md` for a host change.
- **Backups:** read-only Atlas user `wheredid-backup`, its URI in the Keychain (`wheredid-mongodb-backup`), and a first backup in `~/Backups/WhereDid` that test-restored with matching counts. Run by hand for now (`backend/scripts/backup_db.sh`).
- **Done from the security checklist:** secret scanning and push protection on, read-only Actions permissions by default, Atlas app user limited to `readWrite@wheredid`, `ADMIN_TOKEN` of at least 32 characters (production won't start otherwise), spoofed `CF-Connecting-IP` rejected, `/docs` and `/openapi.json` return 404, HSTS and CSP headers present, and no console errors while loading the daily (all verified 2026-12-15).

## P0: now (security and launch-critical)

- [ ] **Production smoke test** (`docs/deploy.md`, step 8). Already verified on 2026-12-15, and now checked automatically after every deploy and daily by `.github/workflows/smoke.yml` (see `docs/ci.md`, section 5):
  - [x] the API: `/health` (GET and HEAD) and `/ready` return 200, and CORS allows `https://wheredid.pages.dev` (and no other origin)
  - [x] the site: it loads today's daily in headless Chromium, every API call goes to Render with a 2xx, nothing goes to `localhost`, and there are no console errors. The served CSP matches `frontend/public/_headers`. The bundle's `127.0.0.1:8000` string is only the unused local-dev fallback.

  - [x] a full Daily round works, and the copied result ends with `https://wheredid.pages.dev` (the owner's Dec 16 share text, 2026-12-16). The admin charts and the college-color hints were also confirmed live by the owner on 2026-12-17.

  Still to do:
  - Endless and Mascot work, and so does a phone

  Record the results here.
- [ ] **Watch the first weekly ESPN sync** in the admin view (around Monday 2026-12-22). (The first daily rollover worked: the API served the Dec 17 Daily after midnight Eastern, checked 2026-12-17.)

## P1: soon (security hardening and reliability)

- [ ] **[YOU] Turn on Dependabot alerts** (GitHub > Settings > Code security). They're free and only notify; this was deferred on 2026-12-15. Dependabot *security updates* (auto-PRs) can stay off, because the weekly version-update PRs already target `maxbranch`.
- [ ] **Check the next runs of the post-deploy smoke test** (`smoke.yml`). The first real run, after Render deployed release #44 (`8174d80`) on 2026-12-17, waited for `version.json` to show the new commit and passed all 6 checks. The first daily run (2026-12-18) passed too; GitHub started it about 5 hours after 13:37 UTC, which is normal for scheduled runs. Scheduled runs use the default branch's (`maxbranch`) copy of the test, against production. Still to check: one run started by hand (Actions > Smoke test > Run workflow), not within a few minutes of a merge into `main`.
- [ ] **Confirm the gated Pages deploy on the next release.** Set up on 2026-12-18 with release #49 (`79da36e`): the deploy hook `github-actions-main` exists, `PAGES_DEPLOY_HOOK_URL` is set (the first value saved wasn't the full URL, so the hook call failed with `curl exit 6`; re-set with the full URL), the hook fired (Pages deployment `afa8c05e`), and automatic production deploys are off in Branch control. Left (step 10 in [deploy.md](deploy.md#gated-production-deploys)): on the next release, check that Pages shows one production build, started by the hook after the checks passed, and that the smoke test passes.
- [ ] **Finish the college-color hint cleanup.** The production rewrite ran on 2026-12-16 with release #38: 97 colleges and 957 players, the same list as the dry run. The before → after list, which holds every old value in case it needs restoring, is in `~/Backups/WhereDid/college-colors-before-recolor-2026-12-16.txt`. Left to do:
  - (done 2026-12-16 with release #40: Stephen F. Austin, Lehigh and UMass rewritten, 3 colleges / 6 players; old values in `~/Backups/WhereDid/college-colors-before-overrides-2026-12-16.txt`)
  - review the remaining names by eye and add official names to `COLLEGE_COLOR_OVERRIDES` where the computed one reads wrong. Candidates: Kansas ("Blue and Red", officially crimson and blue), NJIT ("Orange" for its red), Loyola Maryland ("Light Blue and Silver" for green and gray)
- [ ] **The e2e rollover test can't move the API's clock** (`frontend/e2e/streak-persistence.spec.ts`). It rewrites the daily-challenge date instead, so guessing on the next day after a real midnight (a round token for the new day, then the streak extending) isn't covered end to end. Covering it needs a test-only way to set the API's game date (an env override read by `game_today()`), which must never be enabled in production. (The stats dialog half of this item, a missed day still showing the old streak when Stats opened from Endless or Mascot, was fixed on 2026-12-18: the dialog asks `/ready` for the server's game date.)
- [ ] **[YOU] Schedule weekly backups with launchd** (`docs/backups.md`, "Schedule it"). Postponed on 2026-12-15. Until then, run `backend/scripts/backup_db.sh` by hand every week or two, because `daily_challenges` and `events` can't be rebuilt.

## P2: next (accessibility, testing, player-facing features)

- [ ] **Show how many people played today** (and, from the same data, "62% solved it"). A public `GET /game/daily-stats?date=` that returns `{players, solved}` for one date, shown on the Daily screen and the result ticket ("1,204 players today · 62% solved").
  - Count distinct anonymous player hashes (`c` in `events`, already salted per day) on Daily start and finish events. No new tracking, and no per-player data in the response.
  - It counts only browsers that send analytics, so players whose ad blocker stops `/events` are missed. The number runs a little low, which is fine for this.
  - Cache the result for about a minute, so the endpoint isn't a free database query on every page load. Rate-limit it like the other game routes, and only allow today and past dates.
  - Tests: aggregation unit tests (duplicates from one player, several difficulties, empty day), an API test for the response shape, caching and date validation, and an e2e test that the count appears and goes up after a new player finishes.
- [ ] **Color contrast below WCAG AA (4.5:1),** found by the axe scan in the e2e suite. Each needs a palette decision, so show the proposed colors before changing anything. They're tracked in `KNOWN_ISSUES` in `frontend/e2e/a11y.spec.ts`, and any *new* violation still fails the test. Remove entries there as they're fixed.
  - Wrong-guess rows: cream on brick `#c1453a` (4.3:1; the "Wrong" label at 90% opacity is 3.7:1).
  - "Correct" label on grass `#3f9d5d` (3.0:1).
  - `.locked-note` ("Difficulty is locked…") in `--text-faint` (2.6:1 light, 3.9:1 dark).
  - Hint rung numbers in the light theme (4.48:1).
- [ ] **Dark-theme logo contrast.** Dark college logos (Iowa's black Hawkeye, for one) almost disappear on the dark-green result ticket; see `images/daily-mode-dark.png`. A light backing circle or drop shadow behind the logo in dark mode would fix it.
- [ ] **Add the admin pages to the axe scan.**
- [ ] **Admin sparkline end dot is clipped.** The dot marking the newest value sits at `x = width` in `Sparkline` (`frontend/src/pages/admin/charts.tsx`), so half of it is cut off at the right edge. Inset the line by the dot's radius.
- [ ] **Cover what e2e can't reach yet:**
  - the copy-result fallback textarea (when the clipboard is blocked)
  - a real 503 from an empty database (currently mocked)
  - analytics events posted to the real API (currently recorded in the browser)
- [ ] **Native share sheet on phones.** The Daily share text now ends with the site link. On touch devices, "Copy result" could call `navigator.share` to open the phone's share sheet (Messages, WhatsApp…), keeping the clipboard copy on desktop and as the fallback.
- [ ] **"Close" guesses.** Return `close: true` from `/game/guess` when the wrong school is in the right conference. The UI already shows it in gold and in the share text.
- [ ] **[YOU] Check the AI agents' cost and tune their limits** (`ai-review.yml`, `ai-tests.yml`, see `docs/ci-agents.md`). They have now run on release PRs #38 and #40: the review found no problems on either, and the test agent's 4 tests for the recolor script (on `ai-fix/pr-38-r9-a1`) were correct and merged through #39. Check the runs' cost in the Anthropic Console. Then raise or lower `AI_REVIEW_MAX_USD` and `AI_TESTS_MAX_USD`. After a few good releases, consider making `Claude review` a required check (not the `AI tests / ...` checks, which only run when code changed).
- [ ] **Turn on the React Compiler lint rules** from `eslint-plugin-react-hooks` 7 (`refs`, `set-state-in-effect`, `purity`). The ESLint 10 upgrade (2026-12-15) kept only the two hooks rules used before. The full preset flags 12 spots (latest-callback refs set during render, setState at the start of effects) in `App.tsx`, `CollegeInput.tsx`, `ErrorState.tsx`, `StreakGame.tsx`, `GamePage.tsx`, `admin/LogsTab.tsx` and `admin/hooks.ts`. They're style, not bugs, but fixing them changes hook behaviour, so do it in its own PR.

## P3: later (nice to have)

- [ ] **Endless/Mascot retry after "Play again" excludes the previous run's players.** If the first round fetch of a new run fails, the error screen's "Try again" calls `loadRound(seenIds)` (`frontend/src/components/StreakGame.tsx`, the `ErrorState` `onRetry`), and `seenIds` still holds the last run's ids, so they're sent as `exclude`. Harmless (a slightly smaller pool for one round), but the retry should use the same list the failed call used.
- [ ] **Preview environment for PRs.** Point the Pages preview (`maxbranch.wheredid.pages.dev`) at a separate backend and database instead of production, then run e2e against the preview URL.
- [ ] **Draft year on revealed players**, to fill the "Class of" slot on the ticket stub. Needs the per-athlete ESPN endpoint for star-tier players only (see `docs/gameplay.md`).
- [ ] **Remaining gameplay UX ideas** from `docs/gameplay.md`:
  - a player card with headshot and "QB · #15 · Chiefs" before the guess
  - a tier badge in Endless
  - "Did you know" facts on reveal
- [ ] **Coverage reports.** Publish pytest and vitest coverage on PRs and track the trend; don't block on a threshold at first.
- [ ] **Skip e2e on docs-only PRs (optional).** Measured on 2026-12-16: CI isn't slow. Jobs start within seconds, caches hit, jobs already run in parallel, and push to all checks green takes about 2 minutes (63 s without e2e). Skipping e2e when only `docs/` or `*.md` changed would save about 55 s per docs PR. It can't be a `paths:` filter, because `Playwright (Chromium)` is a required check and would stay pending; it needs a first step in the job that checks the changed files and exits early with success. Small gain, so only if docs PRs start to feel slow.
- [ ] **Performance and accessibility budgets.** Lighthouse CI on the built site (bundle size, load time, accessibility score), as a warning first.
- [ ] **Decide whether the Docker image scan should block.** `Docker image (scan)` (Trivy) only reports for now. After a few weeks, look at its findings: if they stay few and fixable, make it fail on fixable CRITICAL findings and add it to the required checks. First run (2026-12-18, PR #45) found 3 HIGH, none CRITICAL: CVE-2026-150246 in Debian's `passwd`/`login.defs` (only used by `useradd` at build time) and CVE-2025-47273 in the `setuptools` bundled with the base image (not used at runtime). Both ship in `python:3.15-slim` itself, and the pinned digest is still the newest, so they clear when Dependabot proposes a newer base image.
- [ ] **Release tags.** `CHANGELOG.md` (one entry per merge into `main`, with revert notes) and the "How to roll back" section of `docs/deploy.md` exist since 2026-12-16. Left: tag each release on merge (e.g. `v2026.12.16`, or `-2` for a second release that day) and create a GitHub Release from the changelog entry, so every deploy has a name. Could be a small workflow on push to `main`.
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

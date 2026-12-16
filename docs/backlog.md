# Backlog

Outstanding work that isn't done yet, so it isn't lost between sessions. When you finish an item, delete it here in the same PR. When you find new follow-up work, add it here instead of leaving it in a chat or a PR comment.

Items marked **[YOU]** need the owner (accounts, secrets, dashboards). Everything else can be done in code.

_Last updated: 2026-12-15._

## Next up

The API is live at https://wheredid-api.onrender.com and the site at https://wheredid.pages.dev. `VITE_API_URL` and `NODE_VERSION=20` are set in Pages for Production and Preview, and both sites were verified loading the daily on 2026-12-15. Both deploy from `main`. **Anything merged into `main` deploys.** The post-launch PR #19 merged on 2026-12-15: `HEAD /health` returns 200 and Pages built the merge commit.

- [ ] **[YOU] Confirm Render waits for checks.** The #19 merge deployed about 40 seconds after merging, before CodeQL, npm audit and the frontend job had finished. That's probably because the commit that adds `autoDeployTrigger: checksPass` was itself deployed under the old rule. In Render > `wheredid-api` > **Settings > Build & Deploy**, Auto-Deploy should say **After CI checks pass**. On the next merge, check that the deploy starts only after every check on the merge commit is green.
- [ ] **[YOU] Copy `ROUND_TOKEN_SECRET` and `ANALYTICS_SALT` from Render** (service > Environment) into the Keychain as `wheredid-round-token-secret` and `wheredid-analytics-salt`. Today they exist only in Render, and a host change needs them (see `docs/data-migration.md`).
- [ ] **[YOU] Optional: schedule weekly backups with launchd** (`docs/backups.md`, "Schedule it"). Backups are set up as of 2026-12-15: a read-only Atlas user `wheredid-backup`, its URI in the Keychain (`wheredid-mongodb-backup`), and a first backup in `~/Backups/WhereDid` that test-restored with matching counts. Until this is scheduled, run `backend/scripts/backup_db.sh` by hand now and then.
- [ ] **[YOU] UptimeRobot isn't set up yet.** Add a monitor on `/health` every 5 minutes (a plain HTTP(s) monitor works now that `/health` answers HEAD; a Keyword monitor for `healthy` works too), plus one on `/ready` every 15–30 minutes with alerts on. Until then, the free Render instance sleeps after 15 idle minutes and the weekly ESPN sync can be missed. See `docs/deploy.md`, step 3. `/ready` answers GET with 200 but HEAD with 405 (checked 2026-12-15), so its monitor must be a **Keyword** monitor (keyword `"status":"ready"`), not a plain HTTP(s) one.
- [ ] **Watch the first daily rollover** at midnight US Eastern, and the first weekly ESPN sync in the admin view.

## CI/CD: strengthen the pipeline end to end

Today, every push and PR to `main` and `maxbranch` runs `ci.yml`: backend pytest, plus frontend lint, unit tests (vitest) and build. Playwright end-to-end tests (`e2e.yml`) run only on PRs into `main` and by hand. Render deploys only after every GitHub check on the `main` commit passes (`autoDeployTrigger: checksPass` in `render.yaml`). Cloudflare Pages still deploys on every push to `main`, whatever CI says. Since 2026-12-15, `main` is protected: merging needs a PR with `Backend (pytest)`, `Frontend (lint + build)`, `Analyze (python)`, `Analyze (javascript-typescript)` and `Playwright (Chromium)` green, and force-pushes and deletion are blocked (admins can still bypass in an emergency). The audit jobs are left optional so a new upstream advisory doesn't block every merge.

- [ ] **Gate the Pages deploy on CI too.** Render already waits for checks. Pages has no equivalent setting, so deploying the frontend from a workflow step after CI passes (`wrangler pages deploy`, with an API token secret) would replace its own Git integration.
- [ ] **Post-deploy smoke test.** After Render and Pages deploy, a workflow hits `https://wheredid.pages.dev`, the API's `/health` and `/ready`, and loads today's daily, then alerts on failure. Covers config mistakes that tests can't see (env vars, CORS, CSP).
- [ ] **Run e2e on a schedule against `maxbranch`** (e.g. nightly), so breakage is caught before the PR into `main`, without slowing every push.
- [ ] **Preview environment for PRs.** Point the Pages preview (`maxbranch.wheredid.pages.dev`) at a separate backend and database instead of production, then run e2e against the preview URL.
- [ ] **Coverage reports.** Publish pytest and vitest coverage on PRs and track the trend; don't block on a threshold at first.
- [ ] **Docker image build in CI.** Build `backend/Dockerfile` on every PR (and optionally scan it), so the image is never first built by Render.
- [ ] **Faster CI.** Cache Playwright browsers and pip/npm, run backend and frontend jobs in parallel, and skip jobs when only docs changed (path filters).
- [ ] **Performance and accessibility budgets.** Lighthouse CI on the built site (bundle size, load time, accessibility score), as a warning first.
- [ ] **Release notes and versioning.** Tag releases on merge to `main`, and set `GIT_SHA` so the admin view shows the running commit.

## Deployment

Atlas, Render and Pages were set up on 2026-12-15; see `docs/deploy.md`. UptimeRobot is still to do (under Next up). For plan, host, database or domain changes, see `docs/data-migration.md`.

- [ ] **[YOU] Upgrade Render to Starter (~$7/month) once there are real users.** The free instance depends on the UptimeRobot keep-alive, restarts often (wiping rate limits, admin logs and traces), and has 0.1 CPU for the morning burst. Starter never sleeps and has 0.5 CPU. Change `plan: free` to `plan: starter` in `render.yaml` in the same PR. See "When to scale up" in `docs/hosting.md`.

## Scaling (only when traffic calls for it)

The architecture review (2026-12-15, "When to scale up" in `docs/hosting.md`) found the stack right for 1K daily players and able to reach 50–100K without a redesign. Start each item only when its trigger appears.

- [ ] **Size the analytics caps to traffic.** Trigger: daily players pass about 2K, or the admin view shows events dropped. `ANALYTICS_MAX_EVENTS_PER_DAY` (50K default) is reached at roughly 2–5K daily players. On M0 the real limit is storage (`ANALYTICS_MAX_STORED_EVENTS`, 1M, about 200 MB), so sample guess events, shorten `ANALYTICS_GUESS_TTL_DAYS`, or move to Atlas Flex before raising the caps.
- [ ] **Phase 1: in-memory player and daily cache.** Trigger: about 5–10K daily players, or Atlas M0 nearing about 100 ops/s. Hold active players and colleges in memory, refreshed after each sync and on a TTL, and cache each date's daily pick. Today each daily-challenge request does 2 uncached reads (`GameService.get_daily_challenge`).
- [ ] **Phase 2: prepare for several instances.** Trigger: about 25K daily players, or Starter CPU steadily above 70%.
  - move the ESPN sync to a Render Cron Job (`scripts/sync_players.py`) and set `AUTO_SYNC=false` on web instances
  - move rate limiting to Cloudflare WAF rules on a custom API domain (Redis only if per-player limits are still needed)
  - replace sync-triggered cache invalidation (`invalidate_college_cache`) with a TTL or version check
  - decide whether admin logs and traces stay per instance or go out through `app/observability/otel.py`
  - then drop the one-worker rule (Dockerfile `CMD`, README) and run 2–3 instances
- [ ] **[YOU] Atlas Flex, then M10.** Flex (~$8–30/month) when M0's ops/s or 512 MB becomes the limit; M10 (~$57/month) when backups and an SLA matter.

## Code follow-ups

- [ ] **Remove the tokenless guess path and the `used` query param** on `/game/daily-challenge` one release after the round-token frontend is live (see `docs/round-tokens.md`, Compatibility). `used` exists only to migrate old saved games, and today it lets a script reach the answer in two requests.
- [ ] **"Close" guesses.** Return `close: true` from `/game/guess` when the wrong school is in the right conference. The UI already shows it in gold and in the share text.
- [ ] **Draft year on revealed players**, to fill the "Class of" slot on the ticket stub. Needs the per-athlete ESPN endpoint for star-tier players only (see `docs/gameplay.md`).
- [ ] **Remaining gameplay UX ideas** from `docs/gameplay.md`:
  - a player card with headshot and "QB · #15 · Chiefs" before the guess
  - a tier badge in Endless
  - "Did you know" facts on reveal
- [ ] **Global daily stats.** A `GET /game/daily-stats?date=` endpoint, so the ticket can show "62% of players solved today's".
- [ ] **No-repeat check in both directions,** if an archive of past dailies is ever added (`popularity.py` only looks backwards).
- [ ] **Shrink the screenshots** in `images/ui-pass/` (about 5 MB at 2x) if repo size matters.

## Accessibility and testing follow-ups

- [ ] **Color contrast below WCAG AA (4.5:1),** found by the axe scan in the e2e suite. Each needs a palette decision, so they're tracked in `KNOWN_ISSUES` in `frontend/e2e/a11y.spec.ts`; any *new* violation still fails the test. Remove entries there as they're fixed.
  - Wrong-guess rows: cream on brick `#c1453a` (4.3:1; the "Wrong" label at 90% opacity is 3.7:1).
  - "Correct" label on grass `#3f9d5d` (3.0:1).
  - `.locked-note` ("Difficulty is locked…") in `--text-faint` (2.6:1 light, 3.9:1 dark).
  - Hint rung numbers in the light theme (4.48:1).
- [ ] **Add the admin pages to the axe scan.**
- [ ] **Cover what e2e can't reach yet:**
  - the copy-result fallback textarea (when the clipboard is blocked)
  - a real 503 from an empty database (currently mocked)
  - analytics events posted to the real API (currently recorded in the browser)

## Security follow-ups

The threat model, findings and the full owner checklist are in `docs/security.md`.

- [ ] **[YOU] Owner security checklist** from `docs/security.md`:
  - 2FA on GitHub, Render, Cloudflare and Atlas
  - Dependabot alerts and Dependabot security updates (deliberately deferred on 2026-12-15; still off). Secret scanning and push protection are on.
  - read-only Actions permissions by default
  - an Atlas user limited to `wheredid`
  - an `ADMIN_TOKEN` of at least 32 characters (production refuses to start otherwise)
- [ ] **Confirm `/docs` returns 404 in production** and the site loads with no CSP errors in devtools.
- [ ] **Narrow the CSP `connect-src`** in `frontend/public/_headers` from `https://*.onrender.com` to the exact API URL once it's known.
- [ ] **Lock Python dependencies with hashes,** e.g. `pip-compile --generate-hashes`. Today only direct dependencies are pinned.
- [ ] **Major upgrades of dev tooling** (vite, vitest, eslint, esbuild) to clear their remaining npm advisories. These are dev-only, so the site isn't exposed.

## Accepted trade-offs (don't "fix" without a decision)

- **Hints are hidden only in the UI.** The API still sends them, so they can be read in developer tools.
- **A player can reach the answer** by starting a round and using up the guesses. Round tokens stop direct lookup, not this.
- **Anyone can lock the admin view (not the game) for a few minutes** by sending bad tokens. That's the price of the global cap that stops password guessing from many IPs.
- **Rate limits live in memory** and reset when the server restarts. A large botnet can still overwhelm a free instance; that needs a paid edge or WAF.
- **Admin logs and traces live in memory** and reset when the free Render instance restarts. Game analytics are kept in Atlas for 90 days.

## Later, maybe

- **Fully static hosting:** a daily GitHub Action writes the game data into the site, with no server or database. It's $0 and has no cold starts, but means moving game logic to the frontend and finding another home for admin analytics. See `docs/hosting.md`.

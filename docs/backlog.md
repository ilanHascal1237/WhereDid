# Backlog

Outstanding work that isn't done yet, so it isn't lost between sessions. When you finish an item, delete it here in the same PR. When you find new follow-up work, add it here instead of leaving it in a chat or a PR comment.

Items marked **[YOU]** need the owner (accounts, secrets, dashboards). Everything else can be done in code.

_Last updated: 2026-12-15._

## In progress (post-launch follow-ups, 2026-12-15)

Production is live: frontend at https://wheredid.pages.dev, API at https://wheredid-api.onrender.com, deployed from `main`. Anything merged into `main` deploys. These items are underway on `maxbranch`, not pushed yet.

**Done and committed on `maxbranch`:**
- HEAD on `/` and `/health`
- Render `autoDeployTrigger: checksPass`
- the production build fails without `VITE_API_URL`
- e2e `choose()` helper
- `backend/scripts/backup_db.sh`

**Still to do:**
- [ ] **Finish the e2e stress run** (`--repeat-each=3`, CI settings). It was at 157/186 with no failures. If it ends clean, the suite is considered stable. If anything fails, investigate the cause; don't add retries.
- [ ] **Write `docs/backups.md`** and link it from `docs/README.md` and `docs/deploy.md`. It should cover:
  - what's backed up and why (M0 has no backups; `daily_challenges` and `events` can't be rebuilt)
  - **[YOU]** creating a read-only Atlas user `wheredid-backup` (read@wheredid)
  - storing its URI in the Keychain: `security add-generic-password -a "$USER" -s wheredid-mongodb-backup -w`
  - running `backend/scripts/backup_db.sh`
  - an optional weekly launchd schedule
  - restoring into a scratch database first: `mongorestore --archive=FILE --gzip --nsFrom 'wheredid.*' --nsTo 'wheredid_restore.*'`
  - why not GitHub Actions: anyone signed in can download a public repo's Action artifacts
- [ ] **Update `docs/deploy.md` to match what was actually done:**
  - **Step 1:** user `wheredid-app` with Specific Privileges `readWrite@wheredid` (not "any database"). Untick "Automate security setup" when creating the cluster, and delete the quickstart admin user.
  - **Step 3:** a UptimeRobot **Keyword** monitor (GET `/health`, keyword `healthy`). Note that HEAD now works once this release is deployed.
  - **Step 6:** verified on 2026-12-15. `CF-Connecting-IP` carries the real client IP, a spoofed `X-Forwarded-For` is ignored, and a spoofed `CF-Connecting-IP` gets a 403 from Cloudflare.
  - Mention `checksPass` and the new build-time `VITE_API_URL` check.
- [ ] **Update this backlog:**
  - mark the `CF-Connecting-IP` check (Security follow-ups, and R3 in `docs/security.md`) as verified
  - replace the "Database backups" item with the remaining **[YOU]** setup
  - remove the "Gate deploys on CI" item for Render (done; Pages still deploys on its own)
- [ ] **[YOU] Cloudflare Pages:** make sure `VITE_API_URL` is set for **Preview** as well as Production. Preview builds (e.g. `maxbranch`) now fail without it.
- [ ] **[YOU] Optional: branch protection on `main`** requiring the CI checks (see below).
- [ ] **Push `maxbranch` and open the PR into `main`.** CI, CodeQL and E2E must pass before merging, since merging deploys.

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
  - GitHub secret scanning with push protection, and Dependabot alerts
  - read-only Actions permissions by default
  - an Atlas user limited to `wheredid`
  - an `ADMIN_TOKEN` of at least 32 characters (production refuses to start otherwise)
- [ ] **After the first deploy:** confirm a spoofed `CF-Connecting-IP` is rejected or overwritten by Render's edge, since every per-client limit trusts it. Also confirm `/docs` returns 404 and the site loads with no CSP errors in devtools.
- [ ] **Narrow the CSP `connect-src`** in `frontend/public/_headers` from `https://*.onrender.com` to the exact API URL once it's known.
- [ ] **Lock Python dependencies with hashes,** e.g. `pip-compile --generate-hashes`. Today only direct dependencies are pinned.
- [ ] **Major upgrades of dev tooling** (vite, vitest, eslint, esbuild) to clear their remaining npm advisories. These are dev-only, so the site isn't exposed.
- [ ] **Database backups:** Atlas M0 has none. Add a scheduled `mongodump`, e.g. a weekly GitHub Action to a private artifact, or accept that the data can be rebuilt from ESPN. Only the analytics and daily-pick history can't be rebuilt.

## Accepted trade-offs (don't "fix" without a decision)

- **Hints are hidden only in the UI.** The API still sends them, so they can be read in developer tools.
- **A player can reach the answer** by starting a round and using up the guesses. Round tokens stop direct lookup, not this.
- **Anyone can lock the admin view (not the game) for a few minutes** by sending bad tokens. That's the price of the global cap that stops password guessing from many IPs.
- **Rate limits live in memory** and reset when the server restarts. A large botnet can still overwhelm a free instance; that needs a paid edge or WAF.
- **Admin logs and traces live in memory** and reset when the free Render instance restarts. Game analytics are kept in Atlas for 90 days.

## Later, maybe

- **Fully static hosting:** a daily GitHub Action writes the game data into the site, with no server or database. It's $0 and has no cold starts, but means moving game logic to the frontend and finding another home for admin analytics. See `docs/hosting.md`.

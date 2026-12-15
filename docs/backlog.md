# Backlog

Outstanding work that isn't done yet, so it isn't lost between sessions. When you finish an item, delete it here in the same PR. When you find new follow-up work, add it here instead of leaving it in a chat or a PR comment.

Items marked **[YOU]** need the owner (accounts, secrets, dashboards). Everything else can be done in code.

_Last updated: 2026-12-15._

## Next up

Production is live: frontend at https://wheredid.pages.dev, API at https://wheredid-api.onrender.com, both deployed from `main`. **Anything merged into `main` deploys.**

- [ ] **[YOU] Cloudflare Pages:** set `VITE_API_URL` for **Preview** as well as Production. Since the post-launch PR, a production-mode build fails without it, and Pages builds preview branches like `maxbranch` that way.
- [ ] **[YOU] Database backups:** M0 has none. The script is ready (`backend/scripts/backup_db.sh`); the remaining setup is in `docs/backups.md`:
  - create a read-only Atlas user `wheredid-backup` (read@wheredid)
  - install `mongodb-database-tools`
  - store the URI in the Keychain
  - optionally schedule it weekly with launchd
- [ ] **[YOU] Optional: switch the UptimeRobot monitor to plain HTTP(s)** once the HEAD support is deployed. The Keyword monitor keeps working either way.
- [ ] **Watch the first daily rollover** at midnight US Eastern, and the first weekly ESPN sync in the admin view.

## CI/CD: strengthen the pipeline end to end

Today, every push and PR to `main` and `maxbranch` runs `ci.yml`: backend pytest, plus frontend lint, unit tests (vitest) and build. Playwright end-to-end tests (`e2e.yml`) run only on PRs into `main` and by hand. Render deploys only after every GitHub check on the `main` commit passes (`autoDeployTrigger: checksPass` in `render.yaml`). Cloudflare Pages still deploys on every push to `main`, whatever CI says.

- [ ] **Gate the Pages deploy on CI too.** Render already waits for checks. Pages has no equivalent setting, so deploying the frontend from a workflow step after CI passes (`wrangler pages deploy`, with an API token secret) would replace its own Git integration.
- [ ] **[YOU] Branch protection on `main`** (GitHub > Settings > Branches > Add rule for `main`):
  - require a pull request before merging
  - require the status checks `Backend (pytest)`, `Frontend (lint + build)`, `Analyze (python)`, `Analyze (javascript-typescript)` and `Playwright (Chromium)`
  - block force-pushes and deletions

  Because Render waits for checks, this mainly stops a red PR from being merged at all.
- [ ] **Post-deploy smoke test.** After Render and Pages deploy, a workflow hits `https://wheredid.pages.dev`, the API's `/health` and `/ready`, and loads today's daily, then alerts on failure. Covers config mistakes that tests can't see (env vars, CORS, CSP).
- [ ] **Run e2e on a schedule against `maxbranch`** (e.g. nightly), so breakage is caught before the PR into `main`, without slowing every push.
- [ ] **Preview environment for PRs.** Point the Pages preview (`maxbranch.wheredid.pages.dev`) at a separate backend and database instead of production, then run e2e against the preview URL.
- [ ] **Coverage reports.** Publish pytest and vitest coverage on PRs and track the trend; don't block on a threshold at first.
- [ ] **Docker image build in CI.** Build `backend/Dockerfile` on every PR (and optionally scan it), so the image is never first built by Render.
- [ ] **Faster CI.** Cache Playwright browsers and pip/npm, run backend and frontend jobs in parallel, and skip jobs when only docs changed (path filters).
- [ ] **Performance and accessibility budgets.** Lighthouse CI on the built site (bundle size, load time, accessibility score), as a warning first.
- [ ] **Release notes and versioning.** Tag releases on merge to `main`, and set `GIT_SHA` so the admin view shows the running commit.

## Deployment

Done on 2026-12-15 (Atlas, Render, Pages, UptimeRobot); see `docs/deploy.md`.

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
- [x] ~~Confirm a spoofed `CF-Connecting-IP` is rejected~~: verified on 2026-12-15 (real IP in `CF-Connecting-IP`, spoofed `X-Forwarded-For` ignored, spoofed `CF-Connecting-IP` gets a 403). Delete this line next time the backlog is tidied.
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

# Deploy runbook

Step-by-step setup for the $0 stack in [hosting.md](hosting.md):

- **MongoDB Atlas M0** for the data
- **Render**, free web service, for the FastAPI backend (one Docker container, defined in [`render.yaml`](../render.yaml))
- **Cloudflare Pages** for the React frontend, at <https://wheredid.pages.dev>
- **UptimeRobot** (free) to ping `/health` so the Render service doesn't go to sleep

Steps marked **[YOU]** need a person signed in to a provider dashboard, or a decision only the owner can make. Everything else is already in the repo.

## What's already in the repo

| File | Purpose |
| --- | --- |
| `render.yaml` | Render Blueprint: one free web service, Docker runtime (`backend/Dockerfile`, context `backend/`), health check on `/health`, auto-deploy on every commit to `main`, and all non-secret env vars. `MONGODB_URL` is a secret (`sync: false`), so Render asks for it |
| `backend/Dockerfile` | API image: Python 3.15, a **single** uvicorn worker on `$PORT` (see hosting.md, "Run one worker") |
| `.github/workflows/ci.yml` | On push and PR to `main` / `maxbranch`: backend `pytest` (Python 3.15, no live Mongo), and frontend `npm ci`, `npm run lint`, `npm run build` (Node 20) |
| `.github/dependabot.yml` | Weekly pip, npm and Docker base-image update PRs, monthly GitHub Actions updates, all targeting `maxbranch` |
| `.github/workflows/codeql.yml` | CodeQL security analysis (Python, JavaScript/TypeScript) on push, PR and weekly. CI also runs `pip-audit` and `npm audit` |
| `frontend/public/_headers` | Security headers for Cloudflare Pages, including the Content-Security-Policy (see [security.md](security.md#frontend-headers)) |
| `frontend/.env.example` | Documents `VITE_API_URL`, the only frontend build variable |

## Values you'll collect along the way

| Name | Example | Comes from |
| --- | --- | --- |
| `MONGODB_URL` | `mongodb+srv://wheredid:<pw>@cluster0.abcde.mongodb.net/?retryWrites=true&w=majority` | Atlas, step 1 |
| Render API URL | `https://wheredid-api.onrender.com` (Render adds a suffix if the name is taken) | Render, step 2 |
| Pages site URL | `https://wheredid.pages.dev` | Cloudflare, step 4 |

In the commands below, set `API` to your Render URL first:

```bash
API=https://wheredid-api.onrender.com
```

---

## 0. Before you start

- [ ] **[YOU]** Make sure CI is green on `main` (the Actions tab on GitHub). Render and Cloudflare both deploy from `main`.
- [ ] **[YOU]** Choose the daily-puzzle time zone. `render.yaml` sets `GAME_TZ=America/New_York`. To change it, edit `render.yaml` and push.
- [ ] **[YOU]** Optional: in GitHub, Settings > Branches, add a protection rule on `main` that requires the `Backend (pytest)`, `Frontend (lint + build)` and `Playwright (Chromium)` checks to pass (see backlog.md).

## 1. MongoDB Atlas (M0, free)

All **[YOU]**, because Atlas has to be set up in its web UI.

1. Sign in at <https://cloud.mongodb.com> and create a project called `WhereDid`.
2. **Create a cluster:** choose **M0 (Free)**, provider **AWS**, region **us-east-1 (N. Virginia)**. That's the region `render.yaml` uses for the API (`region: virginia`). Keep the two in the same region. **Untick "Automate security setup"**. Otherwise Atlas creates a quickstart admin user with access to every database, and adds your current IP.
3. **Database Access > Add New Database User:**
   - Authentication: password. Username `wheredid-app`, with a long generated password.
   - Privileges: **Specific Privileges** > `readWrite` on database `wheredid`. Not "Read and write to any database", and not `atlasAdmin`.
   - If a quickstart admin user was created anyway, **delete it**. The app only needs `wheredid-app`.
   - For backups, also create a read-only `wheredid-backup` user. See [backups.md](backups.md).
4. **Network Access > Add IP Address:** `0.0.0.0/0`. Render's outbound addresses are shared and can change, so this is the simple option, and the strong password is what protects the database. If you'd rather allowlist, Render publishes outbound IP ranges per region (look for "outbound IPs" in the Render docs or the service's **Connect** menu). Add those instead, and update them if Render changes them.
5. **Connect > Drivers > Python:** copy the `mongodb+srv://...` string and put the real password in place of `<password>`. URL-encode any special characters in the password. This is your `MONGODB_URL`.
6. Optional check from your laptop:
   ```bash
   cd backend
   MONGODB_URL='mongodb+srv://...' python -c "from pymongo import MongoClient; import os; print(MongoClient(os.environ['MONGODB_URL']).admin.command('ping'))"
   ```
   It should print `{'ok': 1.0, ...}`.

You don't need to create the `wheredid` database ahead of time. It's created on the first write.

## 2. Render (backend, free)

1. **[YOU]** Sign in at <https://dashboard.render.com> with GitHub. No credit card is needed for the free plan.
2. **[YOU]** **New > Blueprint**, connect the GitHub account, and pick the WhereDid repo. Branch: `main`. Render reads `render.yaml` from the repo root and shows one service, `wheredid-api` (free, Docker).
3. **[YOU]** Render prompts for the two secrets (marked `sync: false`, so they're never stored in the repo):
   - `MONGODB_URL`: paste the Atlas string from step 1.
   - `ADMIN_TOKEN`: the password for the admin view at `https://wheredid.pages.dev/#admin`. Generate one with `python3 -c "import secrets; print(secrets.token_urlsafe(32))"` and keep it in a password manager. It must be at least 32 characters, or the API refuses to start.

   Then click **Apply**. `ANALYTICS_SALT` is generated by Render automatically.
4. Render builds `backend/Dockerfile` and starts the container. Don't set a start command: the Dockerfile's `CMD` runs one uvicorn worker. In the service's **Logs** tab, look for these lines:
   - `Starting WhereDid API` with `"app_env": "production"` and `"cors_origins": ["https://wheredid.pages.dev", "https://maxbranch.wheredid.pages.dev"]`
   - `MongoDB indexes ensured`
   - `Player data is missing or stale; starting ESPN sync`, then `ESPN sync finished` with about 2,600 players. On the free plan's 0.1 CPU this can take a minute or two.
5. **[YOU]** Copy the service URL from the top of the service page, for example `https://wheredid-api.onrender.com`.
6. Quick check:
   ```bash
   curl -fsS $API/health
   curl -fsS $API/ready          # 200 with "players": ~2600 once the sync finished
   curl -fsS "$API/game/daily-challenge?difficulty=easy" | head -c 300; echo
   ```

**Initial data.** A fresh database fills itself: with `AUTO_SYNC=true`, the API syncs from ESPN on startup whenever there are no players or the data is older than 7 days. You don't need to run anything. If you want to fill Atlas before the first deploy, or force a refresh, run the sync once from your laptop:

```bash
cd backend
pip install -r requirements.txt
MONGODB_URL='mongodb+srv://...' python scripts/sync_players.py
```

**What `render.yaml` sets.** These are the exact env vars on the service:

| Variable | Value | Where it's set |
| --- | --- | --- |
| `MONGODB_URL` | your Atlas `mongodb+srv://` string | **[YOU]** in the Render prompt (secret) |
| `APP_ENV` | `production` | `render.yaml` |
| `GAME_TZ` | `America/New_York` | `render.yaml` |
| `AUTO_SYNC` | `true` | `render.yaml` |
| `FRONTEND_URL` | `https://wheredid.pages.dev` | `render.yaml` |
| `DATABASE_NAME` | `wheredid` | `render.yaml` |
| `PORT` | `10000` | `render.yaml` (Render's default web port) |
| `CLIENT_IP_HEADER` | `CF-Connecting-IP` | `render.yaml` (see step 6) |
| `TRUST_PROXY_HEADERS` | `true` | `render.yaml` (also the Docker default) |

To change one of the non-secret values, edit `render.yaml` and push to `main`. Values defined in the Blueprint can be overwritten by the next Blueprint sync, so don't change them only in the dashboard. Optional extras like `LOG_LEVEL` or `GUESS_RATE_LIMIT_PER_MINUTE` are described in `backend/.env.example`.

**Free-plan limits worth knowing:**

- The service spins down after 15 minutes without inbound requests, and the next request waits about a minute while it starts. Step 3 prevents that.
- Each workspace gets 750 free instance hours a month. One service kept awake all month uses at most 744, so **don't keep a second free service awake** in the same workspace, or both get suspended near the end of the month.
- `render.yaml` sets `autoDeployTrigger: checksPass`: a push to `main` deploys only after every GitHub check on that commit (CI, CodeQL) passes. If a check fails, Render skips the deploy and the old version keeps running. Cloudflare Pages still builds on every push, whatever CI says.
- Render may restart free services at any time. That's harmless here: data lives in Atlas, and the in-memory rate-limit table just resets.

## 3. Keep-alive (UptimeRobot, free)

The keep-alive also keeps the weekly ESPN sync running, because the sync loop only runs while the process is awake.

1. **[YOU]** Sign up at <https://uptimerobot.com> (free plan).
2. **[YOU]** **Add New Monitor:**
   - Type **Keyword**. It sends GET and checks the body, so it works whether or not the deployed API supports HEAD.
   - URL `https://<your-render-url>/health`, keyword `healthy`, alert when the keyword is **not** found.
   - Interval **5 minutes**. Anything under 15 minutes keeps Render awake.

   Since PR #19 (2026-12-15), `/` and `/health` also answer HEAD, so a plain **HTTP(s)** monitor (which sends HEAD) works too. Either type is fine.

   `/health` never touches the database, so a Mongo blip won't look like an outage.
3. **[YOU]** Optional: add a second monitor on `/ready`, at a 15–30 minute interval, with alerts on. Make it a **Keyword** monitor for `"status":"ready"` with **Start incident when keyword does not exist**: `/ready` answers HEAD with 405, so a plain HTTP(s) monitor would always show Down. It returns 503 when Atlas is unreachable or there are no players, so it catches the problems `/health` deliberately ignores.

## 4. Cloudflare Pages (frontend)

Pages is configured in the dashboard, not from a file in the repo.

1. **[YOU]** At <https://dash.cloudflare.com>, go to **Workers & Pages > Create > Pages > Connect to Git** and pick the WhereDid repo. Name the project `wheredid` so the URL is `https://wheredid.pages.dev`.
2. **[YOU]** Build settings:

   | Setting | Value |
   | --- | --- |
   | Production branch | `main` |
   | Framework preset | `None` (or `Vite`; either works with the settings below) |
   | Root directory (advanced) | `frontend` |
   | Build command | `npm run build` |
   | Build output directory | `dist` |

3. **[YOU]** Environment variables. Set them for **Production** *and* **Preview**. A production build now **fails** if `VITE_API_URL` is unset or isn't an `http(s)` URL (see `frontend/vite.config.ts`), and Pages builds preview branches in production mode too. Pick the environment with the **Production / Preview** dropdown at the top right of the project's **Settings** page, then use **Variables and secrets > Add** (type **Text**) in each:

   | Variable | Value |
   | --- | --- |
   | `VITE_API_URL` | the Render URL from step 2.5, with **no trailing slash** |
   | `NODE_VERSION` | `20` (matches CI) |

   `VITE_API_URL` is baked into the JavaScript at build time. If you change it later, go to **Deployments > Retry deployment** to rebuild. See `frontend/.env.example`.

   The site's security headers, including the Content-Security-Policy, come from `frontend/public/_headers`. Its `connect-src` allows only `https://wheredid-api.onrender.com`. If `VITE_API_URL` points anywhere else (a custom API domain, say), put that origin in `connect-src` too. Otherwise the Pages build fails with an error naming the missing origin, rather than deploying a site whose API calls are all blocked. See [security.md](security.md#frontend-headers).
4. **[YOU]** **Save and Deploy.** When it finishes, check that the site URL is `https://wheredid.pages.dev`. If Cloudflare gave you a different subdomain, put that URL in `FRONTEND_URL` in `render.yaml` and push.
5. **SPA routing:** nothing extra is needed. When there's no `404.html` in `dist`, Pages serves `index.html` for unknown paths. If deep links ever return 404, add `frontend/public/_redirects` with this line:
   ```
   /*  /index.html  200
   ```
6. **Preview deploys:** Pages builds a preview for every branch and PR, for example `https://maxbranch.wheredid.pages.dev`. Those origins aren't allowed by CORS unless you add them (step 5).

## 5. CORS origins

`FRONTEND_URL` holds a **comma-separated list** of allowed origins. `FRONTEND_URLS` and `CORS_ORIGINS` are aliases that are merged in.

- [ ] `render.yaml` already sets `FRONTEND_URL=https://wheredid.pages.dev`.
- [ ] **[YOU]** To allow more origins, list them all and push. For example, a custom domain plus a preview branch:

  ```
  https://wheredid.pages.dev,https://wheredid.app,https://maxbranch.wheredid.pages.dev
  ```

  Wildcards aren't supported. `*` is rejected in production with a configuration error, and the service won't start.

To check, run the following. The response should include `access-control-allow-origin: https://wheredid.pages.dev`:

```bash
curl -sI -X OPTIONS "$API/game/daily-challenge" \
  -H "Origin: https://wheredid.pages.dev" \
  -H "Access-Control-Request-Method: GET" | grep -i access-control
```

## 6. Verify the client IP (rate limiting)

Guesses are rate-limited per client IP (`GUESS_RATE_LIMIT_PER_MINUTE`, default 30). Every request writes one JSON log line with a `client_ip` field, so you can check that the right address is used.

**How the IP reaches the app on Render.** Render's edge is Cloudflare. Sources:

- Render's [PocketBase guide](https://render.com/articles/host-pocketbase-on-render) says Cloudflare adds `CF-Connecting-IP` when it forwards a request to a public Render web service. If a client sends its own `CF-Connecting-IP`, Cloudflare rejects the request with a 403. The same guide says `X-Forwarded-For` is *appended to*, so its leftmost entry is client-controlled.
- Render's [analytics proxy article](https://render.com/articles/how-to-proxy-analytics-through-your-own-domain) found the visitor IP in `True-Client-Ip` and `CF-Connecting-Ip`, and appended to `X-Forwarded-For`.
- Render's [header-test demo](https://github.com/johnbeynon/header-test) shows the same behavior. The `X-Forwarded-For` it shows looks like `<spoofed>, <client>, <cloudflare>, <render internal>`.

> **Verified on 2026-12-15** against `wheredid-api.onrender.com`: `CF-Connecting-IP` carries the real client IP, a spoofed `X-Forwarded-For` is ignored (the logged `client_ip` stays the real one), and a client-supplied `CF-Connecting-IP` gets a 403 from Cloudflare. Re-run the checks below if you change hosts or put another proxy in front.

Render doesn't seem to have a reference page for these headers, so check them yourself after the first deploy. `render.yaml` sets `CLIENT_IP_HEADER=CF-Connecting-IP`. If that header is missing, the API falls back to the rightmost `X-Forwarded-For` entry (`TRUSTED_PROXY_HOPS=1`), then to the TCP peer.

**Check after deploying:**

1. **[YOU]** Find your public IP: `curl -s https://ifconfig.me; echo`
2. **[YOU]** Send a request: `curl -s $API/ >/dev/null`
3. **[YOU]** In Render > service > **Logs**, search for `"path": "/"`. The line's `client_ip` should be the IP from step 1.
4. **[YOU]** Spoofing checks:
   - `curl -s -H "X-Forwarded-For: 1.2.3.4" $API/` must **not** log `client_ip: 1.2.3.4`.
   - `curl -si -H "CF-Connecting-IP: 1.2.3.4" $API/ | head -1` should be a 403 from Cloudflare.

If every request logs the same `10.x.x.x` or Cloudflare (`172.64–71.x.x`, `104.x.x.x`) address, the header isn't arriving. All players would then share one rate-limit bucket. Try these fixes, re-checking after each:

- Set `CLIENT_IP_HEADER=True-Client-IP` in `render.yaml` and push.
- Or remove `CLIENT_IP_HEADER` and set `TRUSTED_PROXY_HOPS` to how far from the right your IP appears in `X-Forwarded-For` (3 in the demo above).

## 7. Custom domain (optional)

This assumes a domain such as `wheredid.app` that you add to Cloudflare as a zone.

1. **[YOU]** Buy the domain. Either use Cloudflare Registrar, or point the domain's nameservers at Cloudflare.
2. **[YOU]** **Site:** in Pages > your project > **Custom domains > Set up a custom domain**, enter `wheredid.app` (and `www.wheredid.app` if you want it). Cloudflare creates the DNS records and the certificate.
3. **[YOU]** **API:** in Render > service > **Settings > Custom Domains**, add `api.wheredid.app`. Render shows a CNAME target, for example `wheredid-api.onrender.com`. In Cloudflare DNS, add `CNAME api -> <target>`, set to **DNS only (grey cloud)**. Leave it grey: Render already sits behind Cloudflare, and proxying it through your own zone as well changes which headers carry the client IP. If you do turn the proxy on, redo step 6.
4. **[YOU]** Update the configuration:
   - In `render.yaml`, set `FRONTEND_URL` to `https://wheredid.app,https://wheredid.pages.dev` and push.
   - In `frontend/public/_headers`, add `https://api.wheredid.app` to `connect-src` and push.
   - In Cloudflare Pages, set `VITE_API_URL` to `https://api.wheredid.app`, then **Retry deployment** so the new value gets built in.
5. Run the smoke test again (step 8) against the custom domain.

## 8. Post-deploy smoke test

Run this after the first deploy, and after any deploy that changes env vars, CORS, or the daily-puzzle logic.

**API (from a terminal):**

- [ ] `curl -fsS $API/health` returns 200.
- [ ] `curl -fsS $API/ready` returns 200, with `"players"` around 2,600 and `"database": "ok"`.
- [ ] `curl -fsS "$API/game/daily-challenge?difficulty=easy"` returns a player.
- [ ] Two calls a few seconds apart return the **same** daily player.
- [ ] `curl -fsS "$API/players/colleges?q=duke"` returns suggestions.
- [ ] `curl -fsS "$API/game/endless/next?league=NBA&difficulty=easy"` and `curl -fsS "$API/game/mascot/next?difficulty=easy"` both return data.
- [ ] The CORS preflight in step 5 shows the right `access-control-allow-origin`.
- [ ] The `client_ip` check in step 6 passes.
- [ ] Render logs show `ESPN sync finished`, with no tracebacks.

**Site (desktop browser, with devtools open):**

- [ ] The site loads over HTTPS and the Console has no CORS or network errors.
- [ ] In the Network tab, API requests go to the Render (or `api.`) URL, **not** `localhost` or `127.0.0.1`. If they go to localhost, `VITE_API_URL` wasn't set at build time.
- [ ] **Daily:** play a round on Easy through to a win or loss. The hints, the college autocomplete and the logo reveal all work.
- [ ] **Endless:** play a few rounds on NBA, NFL and Both.
- [ ] **Mascot:** play a few rounds.
- [ ] Reload the page: the Daily result and streak are still there (localStorage).

**Phone:**

- [ ] Repeat Daily on an actual phone. The guess input is usable and the layout doesn't overflow.

**Next day:**

- [ ] After midnight in `GAME_TZ`, the daily player changes, and a streak continues if you won the day before.
- [ ] UptimeRobot shows the `/health` monitor up all day. Render's **Events** tab shows no spin-downs.

## Rollback

- **Backend:** Render > service > **Events** (or **Deploys**) > pick the last good deploy > **Rollback**.
- **Frontend:** Cloudflare Pages > Deployments > pick the last good deployment > **Rollback to this deployment**.
- **Data:** Atlas M0 has no backups. Restore from `backend/scripts/backup_db.sh` archives; see [backups.md](backups.md). For plan, host, database or domain changes, see [data-migration.md](data-migration.md).

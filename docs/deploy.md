# Deploy runbook

Step-by-step setup for the stack in [hosting.md](hosting.md): **MongoDB Atlas M0** for data, **Railway** for the FastAPI backend (one container), and **Cloudflare Pages** for the React frontend.

Steps marked **[YOU]** need a person signed in to a provider dashboard, or a decision only the owner can make. Everything else is already in the repo.

## What's already in the repo

| File | Purpose |
| --- | --- |
| `.github/workflows/ci.yml` | On push and PR to `main` / `maxbranch`: backend `pytest` (Python 3.11, no live Mongo) and frontend `npm ci`, `npm run lint`, `npm run build` (Node 20) |
| `railway.json` | Railway config-as-code: Dockerfile build from `backend/`, health check on `/health`, 1 replica, restart on failure, redeploy only when `backend/**` changes |
| `backend/Dockerfile` | Container image for the API. It should run a **single** uvicorn worker on `$PORT` (see hosting.md, "Run one worker") |
| `.github/dependabot.yml` | Weekly pip and npm update PRs, monthly GitHub Actions updates, all targeting `maxbranch` |

## Values you'll collect along the way

Keep these somewhere handy. You'll paste them into Railway and Cloudflare.

| Name | Example | Comes from |
| --- | --- | --- |
| `MONGODB_URL` | `mongodb+srv://wheredid:<pw>@cluster0.abcde.mongodb.net/?retryWrites=true&w=majority` | Atlas, step 1 |
| Railway API URL | `https://wheredid-api-production.up.railway.app` | Railway, step 2 |
| Pages site URL | `https://wheredid.pages.dev` | Cloudflare, step 3 |

---

## 0. Before you start

- [ ] **[YOU]** Make sure CI is green on `main` (the Actions tab on GitHub). Railway and Cloudflare both deploy from `main`.
- [ ] **[YOU]** Choose the daily-puzzle time zone (`GAME_TZ`). The default assumption is `America/New_York`.
- [ ] **[YOU]** Optional: in GitHub, Settings > Branches, add a protection rule on `main` that requires the `Backend (pytest)` and `Frontend (lint + build)` checks to pass.

## 1. MongoDB Atlas (M0, free)

All **[YOU]**: Atlas has to be set up in its web UI.

1. Sign in at <https://cloud.mongodb.com> and create a project called `WhereDid`.
2. **Create a cluster:** choose **M0 (Free)**, provider **AWS**, region **us-east-1 (N. Virginia)**, or whichever region you'll pick for Railway in step 2. Keep them in the same region.
3. **Database Access > Add New Database User:**
   - Authentication: password. Username `wheredid`, with a long generated password.
   - Privileges: **Read and write to any database**. Or, tighter: a custom role with `readWrite` on the `wheredid` database only.
4. **Network Access > Add IP Address:** `0.0.0.0/0`. Railway's Hobby plan has no fixed outbound IP, so this is required. The strong password is what protects the database.
5. **Connect > Drivers > Python:** copy the `mongodb+srv://...` string and put the real password in place of `<password>`. If the password has special characters, URL-encode them. This is your `MONGODB_URL`.
6. Optional check from your laptop:
   ```bash
   cd backend
   MONGODB_URL='mongodb+srv://...' python -c "from pymongo import MongoClient; import os; print(MongoClient(os.environ['MONGODB_URL']).admin.command('ping'))"
   ```
   It should print `{'ok': 1.0, ...}`.

You don't need to create the `wheredid` database ahead of time. It's created on the first write, when the backend's ESPN sync runs.

## 2. Railway (backend)

1. **[YOU]** Sign in at <https://railway.com> with GitHub and pick the **Hobby** plan (about $5/month).
2. **[YOU]** **New Project > Deploy from GitHub repo** and pick the WhereDid repo. Allow Railway's GitHub app access to the repo if asked.
3. **[YOU]** Open the new service and go to **Settings**:
   - **Source > Root Directory:** `backend`
   - **Source > Branch:** `main`
   - **Config-as-code > Railway Config File:** `/railway.json`. Railway doesn't look outside the root directory for this file, so the path has to be given explicitly, as an absolute path from the repo root.
   - **Deploy > Region:** the same region as Atlas, for example US East.
   - After saving, check that Settings shows Builder = Dockerfile and Healthcheck Path = `/health`. These come from `railway.json`.
   - **Start command:** leave it empty so the Dockerfile's `CMD` is used. If you ever have to override it, use `uvicorn main:app --host 0.0.0.0 --port $PORT` (one worker).
4. **[YOU]** **Variables** tab. Add:

   | Variable | Value |
   | --- | --- |
   | `MONGODB_URL` | the Atlas string from step 1 |
   | `DATABASE_NAME` | `wheredid` |
   | `FRONTEND_URL` | `https://<your-project>.pages.dev` (you'll get the exact URL in step 3; put a placeholder for now and update it then) |
   | `AUTO_SYNC` | `true` |
   | `GAME_TZ` | `America/New_York` (or what you chose in step 0) |

   Don't set `PORT`. Railway provides it.
5. **[YOU]** **Settings > Networking > Generate Domain.** This gives you the public API URL, for example `https://wheredid-api-production.up.railway.app`. Write it down.
6. Deploy (Railway starts one automatically after the variables change). In **Deployments > View logs**, look for:
   - uvicorn starting on the Railway-assigned port,
   - the ESPN sync starting and finishing within about 15 seconds on the first boot (the database is empty, so the sync runs),
   - the health check passing, after which the deployment shows **Active**.
7. Quick check from your laptop:
   ```bash
   API=https://wheredid-api-production.up.railway.app
   curl -fsS $API/health
   curl -fsS "$API/game/daily-challenge?difficulty=easy" | head -c 300; echo
   ```
   Wait a minute after the first boot before the second request: the daily challenge needs the sync to have filled the database.

## 3. Cloudflare Pages (frontend)

Pages is configured in the dashboard, not from a file in the repo.

1. **[YOU]** At <https://dash.cloudflare.com>, go to **Workers & Pages > Create > Pages > Connect to Git** and pick the WhereDid repo.
2. **[YOU]** Build settings:

   | Setting | Value |
   | --- | --- |
   | Production branch | `main` |
   | Framework preset | `None` (or `Vite`; either works with the settings below) |
   | Root directory (advanced) | `frontend` |
   | Build command | `npm run build` |
   | Build output directory | `dist` |

3. **[YOU]** Environment variables (set them for **Production**, and also for **Preview** if you want preview deploys to work):

   | Variable | Value |
   | --- | --- |
   | `VITE_API_URL` | the Railway URL from step 2.5, with **no trailing slash** |
   | `NODE_VERSION` | `20` (matches CI) |

   `VITE_API_URL` is baked into the JavaScript at build time. If you change it later, go to **Deployments > Retry deployment** to rebuild.
4. **[YOU]** **Save and Deploy.** When it finishes, note the site URL, for example `https://wheredid.pages.dev`.
5. **SPA routing:** the app has no client-side router today, so nothing extra is needed. Also, when there's no `404.html` in `dist`, Pages already serves `index.html` for unknown paths. If a router is added later and deep links return 404, add `frontend/public/_redirects` with this one line:
   ```
   /*  /index.html  200
   ```
6. **Preview deploys:** Pages builds a preview for every branch and PR (for example `https://maxbranch.wheredid.pages.dev`). Those origins aren't in the backend's CORS list, so API calls from previews fail unless you allow them (see step 4).

## 4. CORS origins

The backend allows `localhost` plus the single origin in `FRONTEND_URL` (see `backend/main.py`).

1. **[YOU]** In Railway > Variables, set `FRONTEND_URL` to the exact Pages URL from step 3.4: scheme included, no trailing slash, for example `https://wheredid.pages.dev`. Railway redeploys on its own.
2. To check, run the following. The response should include `access-control-allow-origin: https://wheredid.pages.dev`:
   ```bash
   curl -sI -X OPTIONS "$API/game/daily-challenge" \
     -H "Origin: https://wheredid.pages.dev" \
     -H "Access-Control-Request-Method: GET" | grep -i access-control
   ```
3. If you serve the site from more than one origin (`pages.dev` plus a custom domain, or preview URLs), a single `FRONTEND_URL` isn't enough. The backend's `origins` list has to be extended, for example to read a comma-separated `FRONTEND_URLS` variable. That's a code change in `backend/main.py`.

## 5. Custom domain (optional)

This assumes a domain such as `wheredid.app` that you add to Cloudflare as a zone.

1. **[YOU]** Buy the domain. Either use Cloudflare Registrar, or move the domain's nameservers to Cloudflare.
2. **[YOU]** **Site:** in Pages > your project > **Custom domains > Set up a custom domain**, enter `wheredid.app` (and `www.wheredid.app` if you want it). Cloudflare creates the DNS records and the certificate.
3. **[YOU]** **API:** in Railway > service > **Settings > Networking > Custom Domain**, enter `api.wheredid.app`. Railway shows a CNAME target. In Cloudflare DNS, add `CNAME api -> <target>`, set to **DNS only (grey cloud)** at first so Railway can issue its certificate. You can turn the proxy on afterwards, with SSL mode **Full (strict)**.
4. **[YOU]** Update the configuration:
   - Railway `FRONTEND_URL` = `https://wheredid.app`. If you also keep `pages.dev` or `www` working, see step 4.3.
   - Cloudflare Pages `VITE_API_URL` = `https://api.wheredid.app`, then **Retry deployment** so the new value gets built in.
5. Run the smoke test again (step 6) against the custom domain.

## 6. Post-deploy smoke test

Run this after the first deploy, and after any deploy that changes env vars, CORS, or the daily-puzzle logic.

**API (from a terminal):**

- [ ] `curl -fsS $API/health` returns 200.
- [ ] `curl -fsS "$API/game/daily-challenge?difficulty=easy"` returns a player.
- [ ] Two calls a few seconds apart return the **same** daily player.
- [ ] `curl -fsS "$API/players/colleges?q=duke"` returns suggestions. That confirms the ESPN sync filled Atlas.
- [ ] `curl -fsS "$API/game/endless/next?league=NBA&difficulty=easy"` and `curl -fsS "$API/game/mascot/next?difficulty=easy"` both return data.
- [ ] The CORS preflight in step 4.2 shows the right `access-control-allow-origin`.
- [ ] Railway logs show the ESPN sync finished, with no tracebacks.

**Site (desktop browser, with devtools open):**

- [ ] The site loads over HTTPS and the Console has no CORS or network errors.
- [ ] In the Network tab, API requests go to the Railway (or `api.`) URL, **not** `localhost` or `127.0.0.1`. If they go to localhost, `VITE_API_URL` wasn't set at build time.
- [ ] **Daily:** play a round on Easy through to a win or loss. The hints, the college autocomplete and the logo reveal all work.
- [ ] **Endless:** play a few rounds on NBA, NFL and Both.
- [ ] **Mascot:** play a few rounds.
- [ ] Reload the page: the Daily result and streak are still there (localStorage).

**Phone:**

- [ ] Repeat Daily on an actual phone. The guess input is usable and the layout doesn't overflow.

**Next day:**

- [ ] After midnight in `GAME_TZ`, the daily player changes, and a streak continues if you won the day before.

**Optional:**

- [ ] **[YOU]** Add a free uptime monitor (for example UptimeRobot) on `$API/health`, every 5 minutes.

## Rollback

- **Backend:** Railway > Deployments > pick the last good deployment > **Redeploy**.
- **Frontend:** Cloudflare Pages > Deployments > pick the last good deployment > **Rollback to this deployment**.
- **Data:** Atlas M0 has no backups. Now and then, run `mongodump --uri "$MONGODB_URL" --db wheredid` locally and keep the output, mainly for the `daily_challenges` history.

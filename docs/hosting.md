# Hosting plan

_Written 2026-11-04 as a proposal sized for about 1,000 users. The owner picked the $0 stack, and it has been live since 2026-12-15. Growth to 50–100K players is covered in [When to scale up](#when-to-scale-up). Setup steps are in [deploy.md](deploy.md)._

## Recommendation

Host the frontend on **Cloudflare Pages** (<https://wheredid.pages.dev>), the FastAPI backend as one Docker container on **Render's free web service** ([`render.yaml`](../render.yaml)), and the data on a free **MongoDB Atlas M0** cluster. A free **UptimeRobot** monitor pings `/health` every 5 minutes so Render never puts the service to sleep. Expected cost: **$0/month**, plus an optional domain at about $10–12/year.

This keeps the code almost unchanged: the background ESPN sync, in-memory caches and FastAPI startup all work as they do locally, as long as the process stays awake (that's the pinger's job). The backend code changes this plan needed are done (see [Changes needed](#changes-needed)), and the accounts and configuration were set up on 2026-12-15 ([deploy.md](deploy.md)). The prices in the options table were written from memory; the ones in [When to scale up](#when-to-scale-up) were checked in December 2026. Check each provider's pricing page before changing plans.

## What 1K users needs

At 1,000 users the load is tiny: every option below handles it on its smallest plan. What actually matters is that the app responds right away and the daily puzzle changes at the right time.

| Factor | Estimate at 1K users | Why it matters |
| --- | --- | --- |
| Requests | ~20–40K per day, peaks of a few per second | One small instance is enough |
| Data | ~2,600 players, ~260 colleges, a few MB | Fits in Atlas's free 512 MB tier |
| Sync | ESPN pull of about 15 s, weekly | Needs a process that can run 15 s without being killed |
| Latency | Daily players often arrive in a burst in the morning | A sleeping server (about a minute to wake up on Render free) would greet the first player each day with a hang, so the free plan needs a keep-alive pinger |
| Daily rollover | Puzzle date comes from `GAME_TZ`, not the server clock | Cloud servers run on UTC; without this the puzzle would flip at 7–8 pm US Eastern |

The request estimate assumes most users play the daily game plus a few Endless or Mascot rounds, about 20–40 API calls each.

## Options compared

The owner wants $0, so the pick is a static frontend plus Render's free container, kept awake by a free pinger. The paid alternative (Railway, about $5/month) avoids relying on a pinger. Full serverless is also free but means rewriting how the sync runs, and a VPS is cheapest per dollar but makes you the sysadmin.

| Option | Approx. cost / month | Code changes | Cold starts | Main drawback |
| --- | --- | --- | --- | --- |
| **A. Cloudflare Pages + Render free + Atlas M0 + UptimeRobot (chosen)** | $0 | Time zone, `render.yaml` | None while the pinger runs; ~1 min if it stops | Relies on a pinger; one free always-on service per workspace (750 h/month); Render may restart free services |
| B. Cloudflare Pages + Railway + Atlas M0 | ~$5 | Time zone only | None | Small fixed cost (see [Railway alternative](#railway-alternative)) |
| C. Cloudflare Pages + Fly.io + Atlas M0 | ~$2–5 | Time zone + fly.toml | None | More setup; pay-as-you-go billing |
| D. All on Vercel (Python serverless) + Atlas M0 | $0 | Sync moved to a scheduled job; serverless entry point | ~1–3 s on idle | Hobby plan is non-commercial only; new DB connection on each cold start |
| E. One VPS (Hetzner, DigitalOcean) running app + MongoDB | ~$4–6 | Time zone + server setup | None | You handle OS updates, TLS, backups, and MongoDB yourself |

Cloudflare Pages is picked over Vercel or Netlify for the frontend because its free tier has unmetered bandwidth and allows commercial use. Vercel or Netlify would also work fine at 1K users.

## Recommended architecture

```mermaid
flowchart LR
    Browser["Player's browser<br/>React app (Vite)<br/>streaks in localStorage"]
    Pages["Cloudflare Pages<br/>static React build · free"]
    API["Render free: FastAPI<br/>uvicorn, 1 worker · $0<br/>ESPN sync: checks every 6 h,<br/>syncs if over 7 days old"]
    Pinger["UptimeRobot<br/>GET /health every 5 min"]
    Atlas[("MongoDB Atlas M0<br/>players, daily picks, events<br/>free, 512 MB")]
    ESPN["ESPN site API<br/>rosters and colleges"]

    Browser -- "site files" --> Pages
    Browser -- "API calls" --> API
    Pinger -- "keep-alive" --> API
    API <--> Atlas
    API -- "roster sync" --> ESPN
```

The browser gets the static site from Cloudflare Pages and calls the FastAPI backend on Render directly. Only the backend talks to MongoDB Atlas and the ESPN API, exactly as it does locally today. The browser loads player headshots and college logos straight from ESPN's image CDN.

## Changes needed

The backend changes are done (backend items below); the rest is configuration.

1. **Pin the daily puzzle to a time zone.** Done. "Today" is computed in `GAME_TZ` (default `America/New_York`) with `zoneinfo`, independent of the host's TZ ([backend/app/services/\_\_init\_\_.py](../backend/app/services/__init__.py), `game_today`). `tzdata` is a dependency so this works on slim images. The `date` query parameter is now validated: malformed dates, dates before 2025-01-01 and future dates return 400.
2. **Run one worker, not four.** Done. The Dockerfile runs a single `uvicorn` worker bound to `$PORT`. Startup work (Mongo client, index build, ESPN sync) moved from import time into FastAPI's lifespan, and the sync is guarded by a lock. Don't run several workers (for example `gunicorn -w 4`): each would run its own sync loop and rate-limit table.
3. **Set the CORS origin.** Done in code. `FRONTEND_URL` accepts a comma-separated list (for example `https://wheredid.pages.dev,https://wheredid.com`); `FRONTEND_URLS` and `CORS_ORIGINS` are accepted aliases. With `APP_ENV=production` (the Docker default, and automatic on Render and Railway) localhost origins are dropped, `*` is rejected, and the app refuses to start without an origin or `MONGODB_URL`.
4. **Point the frontend at the API.** Done: `VITE_API_URL=https://wheredid-api.onrender.com` is set in Cloudflare Pages for Production and Preview. It's baked in at build time, so changing it means rebuilding the site. A production build fails without it, and on Pages its origin must also be in the CSP `connect-src` in `frontend/public/_headers` (`vite.config.ts` checks both).
5. **Pin the Python version.** Done: `backend/.python-version` is 3.15 and the Dockerfile uses `python:3.15-slim`.
6. **Health checks.** `GET /health` is a liveness probe that never touches the database. Render's health check (`healthCheckPath` in `render.yaml`) and the UptimeRobot keep-alive both use it. `GET /ready` returns 200 only when Mongo answers and player data exists (503 otherwise), with sync status in the body: point an alerting monitor at it.
7. **Keep rosters fresh.** Done. With `AUTO_SYNC=true` the app checks staleness at startup and every `SYNC_CHECK_INTERVAL_HOURS` (default 6), and re-syncs when data is older than 7 days. Previously the sync only ran at process start, so an always-on container would never refresh.

### Other backend hardening

- Mongo client timeouts of `MONGO_TIMEOUT_MS` (default 5 s). An unreachable database returns 503 with `Retry-After` instead of hanging; route handlers run in the threadpool so a slow database can't block `/health`.
- Indexes are created on startup, including a unique index on `daily_challenges (kind, date)` so two requests at midnight can't store two different picks. If Mongo is unreachable at boot, index creation is retried on every pass of the background loop until it succeeds.
- Players a complete sync no longer finds on a roster are flagged `active: false` and excluded from every pick (see [gameplay.md](gameplay.md)).
- ESPN requests have a per-request timeout (`ESPN_TIMEOUT_SECONDS`, default 10 s) and retry only transient errors.
- Per-IP rate limit on `POST /game/guess` and `POST /game/mascot/guess` (`GUESS_RATE_LIMIT_PER_MINUTE`, default 30, returns 429). It is in-memory, so it only works with one instance. The client IP comes from `CLIENT_IP_HEADER` if set (`CF-Connecting-IP` on Render, via `render.yaml`), otherwise from `X-Forwarded-For` counted `TRUSTED_PROXY_HOPS` from the right when `TRUST_PROXY_HEADERS=true` (the Docker default), otherwise the TCP peer. Each request's log line includes `client_ip`; see [deploy.md](deploy.md#6-verify-the-client-ip-rate-limiting).
- Length limits on guess bodies (422 when exceeded) and `exclude` lists capped at the latest 500 ids.
- JSON logs in production, one line per request with status and duration.
- Dependencies are locked with hashes: `requirements.txt` is generated from `requirements.in` by `pip-compile --generate-hashes`, so every package, transitive ones included, is pinned to an exact version and sha256, and the image installs it with `--require-hashes --only-binary=:all:`. Tests need `pip install -r requirements-dev.txt` (runtime deps plus pytest and httpx2). See "Python dependencies" in the README for how to change a version.

### Environment variables

| Variable | Default | Notes |
| --- | --- | --- |
| `APP_ENV` | `development` (`production` in Docker, and on Render/Railway) | Production requires `MONGODB_URL`, `ROUND_TOKEN_SECRET` and `FRONTEND_URL`, rejects `FRONTEND_URL=*`, and switches to JSON logs |
| `MONGODB_URL` | `mongodb://localhost:27017` | **Required in production.** Atlas `mongodb+srv://` string |
| `DATABASE_NAME` | `wheredid` | |
| `FRONTEND_URL` | none | **Required in production.** Comma-separated origins. `FRONTEND_URLS`, `CORS_ORIGINS` are aliases. `render.yaml` sets the site and the `maxbranch` preview |
| `ROUND_TOKEN_SECRET` | none | **Required in production**, at least 32 characters. Signs round tokens ([round-tokens.md](round-tokens.md)). Render generates it (`generateValue` in `render.yaml`) |
| `GAME_TZ` | `America/New_York` | IANA zone the daily puzzle rolls over in |
| `AUTO_SYNC` | `true` | Run the ESPN sync loop |
| `SYNC_CHECK_INTERVAL_HOURS` | `6` | How often to check whether data is older than 7 days |
| `PORT` | `8000` | `render.yaml` sets `10000`, Render's default |
| `LOG_LEVEL` / `LOG_FORMAT` | `INFO` / `json` in production, `text` otherwise | |
| `MONGO_TIMEOUT_MS` | `5000` | |
| `ESPN_TIMEOUT_SECONDS` | `10` | |
| `GUESS_RATE_LIMIT_PER_MINUTE` | `30` | `0` disables |
| `TRUST_PROXY_HEADERS` | `false` (`true` in Docker) | Only enable behind a proxy that sets `X-Forwarded-For` |
| `TRUSTED_PROXY_HOPS` | `1` | Which `X-Forwarded-For` entry, counted from the right, is the client |
| `CLIENT_IP_HEADER` | none (`CF-Connecting-IP` in `render.yaml`) | Header your edge sets with the client IP; takes precedence over `X-Forwarded-For` |
| `ADMIN_TOKEN` | unset (admin off) | At least 32 characters in production, or the API won't start. See [security.md](security.md) |
| `RATE_LIMIT_PER_MINUTE` | `300` | Requests per minute per client (IPv4 address or IPv6 /64) on every route except `/health`. `0` disables |
| `HEAVY_RATE_LIMIT_PER_MINUTE` | `60` | Tighter per-client limit on the routes that do the most database work (daily challenge, daily stats, endless, mascot, search, colleges, `/ready`). `0` disables |
| `MAX_REQUEST_BODY_BYTES` | `16384` | Larger request bodies get 413 |
| `ALLOW_TEST_GAME_DATE` | `false` | End-to-end tests only: lets a request set the game date with `X-Test-Game-Date`. The API refuses to start with it in production or on Render or Railway. See [testing.md](testing.md#moving-the-apis-game-date-test-only) |
| `DAILY_STATS_MIN_PLAYERS` | `1` | Fewest players before `GET /game/daily-stats` gives more than the player count. The finish count and solve rate need this many players, the stat buckets this many reporters, and the solved-in-X results this many finishers. `1` shows them from the first one |
| `TEST_DAILY_STATS_CACHE_SECONDS` | unset (60 s cache) | End-to-end tests only: how long `/game/daily-stats` caches each date. Refused in production and on Render or Railway, like the flag above. See [testing.md](testing.md#the-players-today-count-test-only) |

`render.yaml` sets `GUESS_RATE_LIMIT_PER_MINUTE=60` in production. Analytics (`ANALYTICS_*`), saved traces (`TRACE_PERSIST_*`), the extra access log (`ACCESS_LOG_JSON`), OpenTelemetry export (`OTEL_*`) and the commit shown in the admin view (`GIT_SHA`; Render sets `RENDER_GIT_COMMIT` itself) are listed in [observability.md](observability.md#environment-variables) (`TRACE_PERSIST_*` under [Saved traces](observability.md#saved-traces)).

## Deployment checklist

Done on 2026-12-15, except the parts of the smoke test still listed in [backlog.md](backlog.md) and the optional domain. Full steps are in [deploy.md](deploy.md).

- [x] **Atlas:** create a free M0 cluster in AWS us-east-1 (same region as `render.yaml`'s `virginia`).
- [x] **Atlas:** add a database user with a strong password, and allow network access from `0.0.0.0/0` (Render's outbound IPs are shared and can change).
- [x] **Code:** time-zone fix, Python pin, Dockerfile, health/readiness checks, `render.yaml` (merge to `main` when reviewed).
- [x] **Render:** New > Blueprint from the repo; paste `MONGODB_URL` when prompted. Everything else comes from `render.yaml`.
- [x] **Render:** watch the logs for "ESPN sync finished", then check `/ready` (should be 200 with `players` around 2,600) and `/game/daily-challenge`.
- [x] **UptimeRobot:** HTTP monitor on `/health` every 5 minutes (keeps the free service awake); optionally a second one on `/ready` with alerts.
- [x] **Cloudflare Pages:** connect the repo, with root `frontend`, build `npm run build`, output `dist`, and `VITE_API_URL` set to the Render URL.
- [x] **Verify** `client_ip` in Render's logs matches your own IP ([deploy.md step 6](deploy.md#6-verify-the-client-ip-rate-limiting)).
- [ ] **Smoke test:** play Daily, Endless and Mascot on desktop and phone, and confirm no CORS errors in the browser console.
- [ ] **Optional:** buy a domain, point it at Pages (site) and Render (`api.` subdomain), and update `FRONTEND_URL` and `VITE_API_URL`.

## Railway alternative

If the pinger setup ever becomes a nuisance (for example Render changes its free plan), Railway's Hobby plan (about $5/month) runs the same `backend/Dockerfile` as an always-on container with no keep-alive needed:

- Root directory `backend`, Dockerfile builder, health check `/health`, one replica.
- The same env vars as `render.yaml`, minus `PORT` (Railway sets it). `APP_ENV` defaults to production on Railway.
- Railway's proxy appends the client IP to `X-Forwarded-For`, so leave `CLIENT_IP_HEADER` unset and keep `TRUST_PROXY_HEADERS=true` with `TRUSTED_PROXY_HOPS=1`. Check `client_ip` in the logs after deploying.

## Risks and open questions

The biggest risk is ESPN, not the hosting: the whole dataset depends on an unofficial API.

- **ESPN API is unofficial.** It can change shape or start blocking cloud IPs without notice. The app already keeps the last good data in Mongo, so a failed sync leaves the game playable on stale rosters. Watch the sync logs after each weekly run.
- **Hotlinked logos.** College logos load straight from ESPN's servers. If ESPN blocks hotlinking, logos break but the game still works.
- **Atlas M0 is shared.** There is no backup or SLA on the free tier. `backend/scripts/backup_db.sh` takes a `mongodump` export, mainly to keep past daily picks; see [backups.md](backups.md).
- **Atlas pauses idle clusters.** Free clusters can be paused after a long stretch with no connections. Steady daily traffic and the API's 6-hourly sync check avoid that.
- **The keep-alive is load-bearing.** If the UptimeRobot monitor stops, Render spins the API down after 15 idle minutes: the first visitor waits about a minute, and the weekly sync only runs while someone is playing. Render may also change or end its free plan; the [Railway alternative](#railway-alternative) is the fallback.
- **Open question: which time zone?** US Eastern midnight is assumed. Pick whatever matches most of your players.
- **Open question: commercial use?** If you ever add ads or payments, check each provider's terms. The recommended stack allows it; Vercel Hobby does not.

## When to scale up

_Reviewed 2026-12-15 for growth from 1K to 50–100K daily players. Prices and limits were checked against third-party summaries of the Render and Atlas pricing pages in December 2026; confirm on the providers' own pages before upgrading._

The architecture scales up without a redesign. Three things make that possible: the dataset is tiny (about 2,600 players, a few MB), round tokens are HMAC-signed so any instance can check any guess (`app/roundtoken.py`), and player progress lives in the browser. What has to change is the hosting tier, plus a small amount of process-local state.

### Capacity estimate

Assumes 20–40 API calls per daily player, with a morning burst of about 10x the average.

| Players/day | Requests/day | Avg / peak req/s | Fits on |
| --- | --- | --- | --- |
| 1K | 20–40K | <1 / ~5 | Today's free stack (Starter recommended once there are real users) |
| 10K | 200–400K | ~4 / ~40 | Render Starter plus the in-memory cache (phase 1). Atlas M0 is borderline without the cache |
| 50–100K | 1–4M | 12–46 / 200–500 | 2–3 paid instances, Atlas Flex or M10, rate limiting at the edge (phase 2) |

### What breaks first, in order

1. **Atlas M0 throughput.** M0 allows about 100 operations per second and 500 connections, and queues or throttles past that. Each daily-challenge request does 2 uncached reads (`GameService.get_daily_challenge`), and Endless and Mascot read candidates on each pick, so a ~40 req/s burst reaches the limit.
2. **One worker on 0.1 CPU.** The free plan has no headroom for a burst. The Dockerfile's `--limit-concurrency 100` answers 503 rather than running out of memory.
3. **Process-local state blocks a second instance:**
   - the ESPN sync loop (each replica would run its own)
   - the rate-limit table (`app/ratelimit.py`)
   - the admin logs and recent traces (`app/observability/ringbuffer.py`); saved error, slow and job traces are already in Mongo
   - the college and candidate caches, which only the process that ran the sync invalidates (`invalidate_college_cache`)
4. **Analytics volume.** Events share M0's 512 MB with the game data (see below).

### Analytics caps

`ANALYTICS_MAX_EVENTS_PER_DAY` defaults to 50,000 per process (see [observability.md](observability.md)). At roughly 10–30 events per player per day, that's reached at about 2–5K daily players. After that, events are dropped silently. Gameplay is unaffected, but the admin stats undercount.

Raising the cap is an env var change, but storage is the real limit on M0. `ANALYTICS_MAX_STORED_EVENTS` (1M, about 200 MB) stops writes before the 512 MB disk fills. To grow, either sample guess events, shorten `ANALYTICS_GUESS_TTL_DAYS`, or move to Atlas Flex (5 GB) and raise both caps.

### Scaling path

Each phase starts only when its trigger shows up in the admin view or in Render's metrics.

**Phase 0, now (1K, $0–7/month).** Keep the stack. Finish the go-live items in [backlog.md](backlog.md). Once there are real users, move Render to **Starter** (about $7/month: 0.5 CPU, 512 MB, never sleeps). That removes the dependence on the UptimeRobot keep-alive, stops the frequent restarts that wipe the in-memory state, and gives 5x the CPU.

**Phase 1, about 5–10K daily players (~$7–15/month). Small code changes:**
- Hold the active players and colleges **in memory** (a few MB). Refresh them after each sync and on a TTL, and cache each date's daily pick. Hot-path Mongo reads drop to nearly zero, which keeps M0 under its operations limit.
- Size the analytics caps to the traffic (above).

**Phase 2, about 25K+ daily players (~$50–100/month). Ready for multiple instances:**
- Move the ESPN sync out of the web process into a **Render Cron Job** running `scripts/sync_players.py`, and set `AUTO_SYNC=false` on web instances.
- Move rate limiting to the **edge**: put the API behind a custom domain on Cloudflare and use WAF rate-limiting rules. Use Redis only if per-player limits are still needed.
- Replace the sync-triggered cache invalidation with a TTL or a data-version check, so every replica refreshes.
- Admin logs and recent traces: either accept that they're per instance, or export them through the existing OpenTelemetry hook (`app/observability/otel.py`). Saved traces (errors, slow requests, jobs) are already shared through Mongo.
- Then drop the "exactly one worker" rule (the Dockerfile `CMD` and the README), and run 2–3 instances.
- Database: Atlas **Flex** (about $8–30/month for up to 500 ops/s, 5 GB), then **M10** (about $57/month) once backups and an SLA matter.

**Not recommended:** fully static hosting (see "Later, maybe" in [backlog.md](backlog.md)). It's cheap at any scale, but it ships the answers to the browser and undoes the round-token anti-cheat work.

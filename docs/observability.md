# Observability and admin view

WhereDid has a built-in, owner-only admin view of request metrics, logs, traces and game analytics. It costs nothing to run: everything is either in the API process's memory or in small, auto-expiring documents in the existing MongoDB database. It works on the free stack (Cloudflare Pages, a free backend such as Render, MongoDB Atlas M0).

## Using it

1. On the backend, set `ADMIN_TOKEN` to a long random string, for example the output of `python -c "import secrets; print(secrets.token_urlsafe(32))"`. Restart the API.
2. Open the site with `#admin` on the end, for example `https://wheredid.pages.dev/#admin`. The game doesn't link to it.
3. Paste the token. It's kept in `sessionStorage`, so closing the tab forgets it. **Lock** forgets it right away.

If `ADMIN_TOKEN` is unset, every `/admin/*` route returns 404, as if it didn't exist.

## What's built in

```mermaid
flowchart LR
    Browser["Game (React)"] -- "game API calls" --> MW
    Browser -- "POST /events<br/>(fire-and-forget)" --> MW
    subgraph API["FastAPI process"]
        MW["Request middleware<br/>request id, timing, JSON access log"]
        Routes["Game routes<br/>+ guess hooks"]
        EventsRoute["POST /events route<br/>validated, rate-limited"]
        Tracer["Tracer<br/>+ Mongo command spans"]
        Buffers[("In-memory ring buffers<br/>logs · traces · metrics")]
        Writer["Event writer<br/>(batched, non-blocking)"]
        TraceWriter["Trace writer<br/>errors, slow, jobs<br/>(batched, non-blocking)"]
        MW --> Routes --> Writer
        MW --> EventsRoute --> Writer
        MW --> Tracer --> Buffers
        Tracer --> TraceWriter
        MW --> Buffers
    end
    Writer --> Events[("Mongo: events<br/>TTL 30-90 days")]
    TraceWriter --> SavedTraces[("Mongo: traces<br/>TTL 14 days")]
    Mongo[("Mongo: players,<br/>daily_challenges")]
    Admin["#admin page"] -- "Bearer ADMIN_TOKEN" --> AdminAPI["/admin/*"]
    AdminAPI --> Buffers
    AdminAPI --> Events
    AdminAPI --> SavedTraces
    AdminAPI -- "analytics report reads" --> Mongo
    Routes -- "GET /game/daily-stats<br/>(cached 60 s)" --> Events
    Tracer -. "optional OTLP" .-> Grafana["Grafana Cloud"]
```

| Piece | Where | What it does |
| --- | --- | --- |
| Request middleware | `backend/app/observability/middleware.py` | Assigns a request id (honours an incoming `X-Request-ID` and returns it as a header). Times each request and records method, route template, status and duration. Writes one JSON log line per request to stdout (logger `wheredid.access`). |
| Tracer | `backend/app/observability/tracing.py` | One trace per request, plus background jobs such as the ESPN sync. Every Mongo command becomes a child span automatically (a pymongo `CommandListener`). `with span("name"):` and `@traced("name")` add more. |
| Log buffer | `backend/app/observability/logs.py` | A standard `logging.Handler` on the root logger. It sits beside whatever other handlers or formatters the app uses. It keeps the last 2,000 records, plus the last 300 WARNING+ records separately, so errors survive bursts of traffic. Tracebacks are kept, truncated to 4 KB. |
| Metrics | `backend/app/observability/metrics.py` | Per route: totals, plus the last 1,024 samples, from which p50/p95/p99 over 5 min, 1 h or 24 h windows are computed. Also a per-minute series for the last 24 h. |
| Saved traces | `backend/app/observability/persist.py` | Copies error, slow and background-job traces to the `traces` collection so they survive restarts. See [Saved traces](#saved-traces). |
| OpenTelemetry export | `backend/app/observability/otel.py` | Optional. See [Grafana Cloud](#grafana-cloud-traces-optional). |
| Game analytics | `backend/app/analytics/` | Tiny event documents in the `events` collection, plus the aggregations behind the **Players & games** tab and the public "players today" count (`daily_stats.py`). |
| Admin API | `backend/app/routes/admin.py` | `/admin/overview`, `/metrics`, `/logs`, `/traces`, `/traces/{id}`, `/analytics`. |
| Event intake | `backend/app/routes/events.py` | `POST /events` for the few things only the browser knows. |
| Admin UI | `frontend/src/pages/admin/` | Lazy-loaded, so it adds nothing to the game's bundle. |

### Admin tabs

- **Overview:** opens with one line that says everything is working, or lists what to look at: the database is down, more than 1% of requests failed in the last hour, errors in the logs, a failed or overdue (over 8 days old) ESPN sync, lost analytics events or full analytics storage, or an OpenTelemetry export error. Below that:
  - today's active players, finished Dailies, and Endless and Mascot runs, each next to the average of the 7 days before
  - active players over 14 days, and today's Daily results by number of guesses
  - requests and average response time over the last hour or 24 hours. These start over with the server, so the time before a restart is left blank and the restart is marked.
  - **Server details** (closed by default): version and commit, memory, players per league, analytics and OpenTelemetry status, and buffer sizes.
- **Players & games:** daily active players, games per mode, daily win rate, guess distribution, hardest dailies (with the most common wrong answers), most common wrong guesses, Endless and Mascot score distributions, and player tier mix when players have a `tier` field.
- **Requests:** a per-route table with request count, requests per minute, 5xx/4xx counts, p50/p95/p99, and when the route was last hit.
- **Logs:** a live tail that polls every 3 s, with a level filter and search. Click a line for its details and a link to its trace.
- **Traces:** recent traces (filter by route, errors, slow) and a span waterfall, with the trace's log lines underneath. **Recent** shows the in-memory traces since the last restart; **Saved** shows the error, slow and job traces kept in Mongo for 14 days.

### Memory budget

All in-memory data is bounded. The worst case is roughly 20-30 MB, typically under 5 MB, which is comfortable on a 512 MB free instance.

| Buffer | Cap |
| --- | --- |
| Logs | 2,000 records + 300 WARNING+; message 1 KB, traceback 4 KB |
| Traces | 500 traces, max 100 spans each, plus the latest run of each background job |
| Metrics | 1,024 samples × max 200 routes, plus 1,440 minute buckets |
| Event queue | 2,000 pending events (extra events are dropped, never block) |
| Rate limiters | 50,000 keys for the app-wide and guess limiters, 10,000 for the analytics limiter (older keys are evicted) |

Requests to `/admin/*` are never traced, counted or kept in the log buffers, so the admin page's own polling doesn't push out real traffic. `/health` is counted in metrics but not traced.

**In-memory logs, traces and metrics reset when the process restarts.** Free instances (Render's free tier, for example) sleep after about 15 minutes idle; production is kept awake by UptimeRobot, but Render can still restart it at any time (and every deploy restarts it), so these views cover "since the last restart". That's fine for spotting problems. Game analytics and saved traces live in Mongo and survive restarts.

### Saved traces

Every finished trace still goes to the in-memory buffer. A trace is also saved to the `traces` collection when it's worth keeping:

- **error:** status 500 or above, a trace error, or any span with an error
- **slow:** `duration_ms` at or above `TRACE_PERSIST_SLOW_MS` (default 500)
- **job:** a background job such as the ESPN sync

Normal fast requests are not saved. Saving works like the event writer: requests only add to a bounded queue (500), and a thread inserts batches every 5 seconds. A full queue, the hourly cap, the storage cap or a Mongo outage drops traces (counted as `saved_traces` in `/admin/overview`) and never slows or fails a request. The writer's own inserts are not traced.

Each document is the trace as the admin API returns it (spans included, about 1-2 KB), with `_id` = `trace_id`, `reason`, `is_error` and `exp`. A TTL index on `exp` deletes it after `TRACE_PERSIST_TTL_DAYS`. The caps keep this to roughly 40 MB of Atlas M0's 512 MB.

| Env var | Default | |
| --- | --- | --- |
| `TRACE_PERSIST_ENABLED` | `true` | `false` turns saving off (the tests do this) |
| `TRACE_PERSIST_SLOW_MS` | `500` | Requests at or above this are saved |
| `TRACE_PERSIST_TTL_DAYS` | `14` | How long saved traces are kept |
| `TRACE_PERSIST_MAX_PER_HOUR` | `300` | Saves per hour per process; protects storage during an outage when every request errors |
| `TRACE_PERSIST_MAX_STORED` | `20000` | Stop saving above this many documents until old ones expire (checked every 10 minutes) |

`GET /admin/traces?saved=true` lists them newest first (same filters; `before` is a `start` timestamp), and `GET /admin/traces/{id}` falls back to the saved copy when a trace is no longer in memory. Log lines are not saved, so an old trace's "Logs in this trace" is usually empty.

## Game analytics

### Events

| Type | Sent by | Fields |
| --- | --- | --- |
| `daily_start` | browser, once per daily | date, league |
| `daily_finish` | browser, once per daily | date, won, guesses used, league, and four stat buckets (current streak, longest streak, win rate, games played) as bucket indexes, never exact numbers |
| `endless_end` | browser, end of each run | score, difficulty, league |
| `mascot_end` | browser, end of each run | score, difficulty |
| `guess` | server, in `/game/guess` and `/game/mascot/guess` | mode, correct, the wrong answer (if wrong), difficulty (`standard` for the Daily), league, player tier if present |
| `daily_result` | server, in `/game/guess` when a Daily round ends | date, won, guesses used, difficulty (all from the round token), league |

`/game/guess` serves both Daily and Endless. The mode, date and difficulty come from the verified round token (`backend/app/analytics/hooks.py`), so an Endless guess on a recent daily player still counts as Endless.

The Daily `daily_start` and `daily_finish` events also feed the one public use of this data: `GET /game/daily-stats` returns how many distinct players started a date's Daily, how many finished and how many won, plus the solve rate (won ÷ finished), shown in the game as "1,204 opened · 1,010 finished · 62% solved". Only those counts leave the server. They're returned from the first player; `DAILY_STATS_MIN_PLAYERS` (default 1) can be raised to null everything but the player count below a minimum. They're cached for 60 s per date and the aggregation has a 3 s `maxTimeMS`. Browsers that block `/events` aren't counted, so the numbers run a little low.

The same response's `results` comes from `daily_result`, which the server writes itself, so it can't be faked from the browser and includes players who block `/events`. It holds `finished`, `solvedIn` (players who solved it in 1, 2, ... guesses, as long as the most guesses anyone used) and `missed`, across every Daily player whatever the round's difficulty, counting only each player's first result of the day, so a replay in another tab adds nothing. It's null below `DAILY_STATS_MIN_PLAYERS` finishers (default 1, so only until someone finishes).

Its `buckets` field counts how many of the day's finishers reported each stat bucket on `daily_finish`, one entry per player, and is null below `DAILY_STATS_MIN_PLAYERS` reporters. It has its own 60 s cache. The Stats tab works out "Top X%" from it in the browser.

Documents use short keys and are about 100-170 bytes each (see `backend/app/analytics/events.py`). `POST /events` accepts only the four browser event types (never `guess` or `daily_result`), validates every field, caps the body at 2 KB, and is rate limited to 30 events a minute (burst of 20) per client. It's sent with `fetch(..., { keepalive: true })` as `text/plain`, so there's no CORS preflight and gameplay never waits on it.

### Storage on Atlas M0 (512 MB)

- Each document carries its own expiry (`exp`, a TTL index): **guesses after 30 days, everything else after 90**.
- `ANALYTICS_MAX_EVENTS_PER_DAY` (default 50,000) caps writes per process per day, `ANALYTICS_MAX_EVENTS_PER_CLIENT_PER_DAY` (500) caps one client, and `ANALYTICS_MAX_STORED_EVENTS` (1,000,000, roughly 200 MB with indexes) stops writes when the collection is that big. All three guard against abuse.
- Rough size at 1,000 daily players: about 20K guess events/day × 30 days plus about 3K outcome events/day × 90 days. That's about 150 MB including indexes in the worst case, typically much less. Lower the TTLs if storage gets tight. Set `ANALYTICS_ENABLED=false` to stop writing entirely.

### Privacy choices

- **No raw IPs are ever stored**, and no names, emails or account ids. The game has no accounts.
- The browser keeps a random id (`wheredid:cid` in localStorage). It's sent as `X-Client-ID` on POST requests, which are already preflighted, so this adds no round trip, and in the `/events` body.
- Before anything is written, the server replaces identity with `c = sha256(salt | date | client id)`, truncated to 16 hex characters. If there's no client id, it uses `sha256(salt | date | IP | user agent)` instead. **Because the date is in the hash, the same person gets an unrelated id each day.** That's enough to count daily active players, but it can't follow anyone across days.
- The salt is `ANALYTICS_SALT` if set. Otherwise it's a random value generated once and stored in the `analytics_meta` collection, so ids stay stable within a day across restarts.
- IPs are never written to Mongo. They're used in memory for rate limiting and the fallback hash, and the app's one-line-per-request log (`wheredid` logger, on stdout and in the admin Logs tab) includes `client_ip` so you can spot abusive clients. No log line includes query strings or request headers.
- Wrong-guess text is lowercased, stripped to letters, digits and basic punctuation, and capped at 48 characters.

## Environment variables

All are optional except `ADMIN_TOKEN`, which is needed to turn on the admin view.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ADMIN_TOKEN` | unset (admin disabled) | Bearer token for `/admin/*` (header only). At least 32 characters in production. Compared in constant time. After 10 bad tokens, a client (IPv4 address or IPv6 /64) gets 429 on every admin request, even with the right token, until it slows down (one attempt per 6 s). More than 60 failures in a burst from all clients together locks admin for everyone for a few minutes. See [security.md](security.md). |
| `ANALYTICS_ENABLED` | `true` | `false` stops writing events. |
| `ANALYTICS_SALT` | auto (stored in Mongo) | Salt for the daily client hash. |
| `ANALYTICS_TTL_DAYS` | `90` | Days to keep outcome events. |
| `ANALYTICS_GUESS_TTL_DAYS` | `30` | Days to keep per-guess events. Only applies to new documents. |
| `ANALYTICS_MAX_EVENTS_PER_DAY` | `50000` | Per-process daily cap on events. |
| `ANALYTICS_MAX_EVENTS_PER_CLIENT_PER_DAY` | `500` | Per-client (IPv4 address or IPv6 /64) daily cap, so one client can't use up the daily cap. |
| `ANALYTICS_MAX_STORED_EVENTS` | `1000000` | When the `events` collection holds this many documents (checked every 10 minutes), new events are dropped until the TTL frees space. Keeps a flood from filling Atlas M0. |
| `ACCESS_LOG_JSON` | `false` | `true` adds a second JSON access line on stdout (the app already logs one line per request with `client_ip`). Records always go to the admin log buffer. |
| `GAME_TZ` | `America/New_York` | Time zone for event dates and the daily rollover. Analytics uses the same setting as the game (`backend/app/config.py`). Production sets it in `render.yaml`. |
| `GIT_SHA` / `RAILWAY_GIT_COMMIT_SHA` / `RENDER_GIT_COMMIT` | unset | Commit shown on the Overview tab. Render and Railway set theirs automatically. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset | Turns on OpenTelemetry export. |
| `OTEL_EXPORTER_OTLP_HEADERS` | unset | Auth header for the OTLP endpoint. |
| `OTEL_SERVICE_NAME` | `wheredid-api` | Service name in OTel. |

## Optional free extras

None of these are required. Each takes a few minutes to set up. Free-tier limits below are approximate and were written from memory, so check each provider's pricing page.

### Cloudflare Web Analytics (page views)

Privacy-friendly page views and Core Web Vitals, with no cookies. If the site is on Cloudflare Pages, turn it on under **Pages project → Metrics → Web Analytics**, with no code change. For any other host, add the one script tag Cloudflare gives you to `frontend/index.html`:

```html
<script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon='{"token": "YOUR_TOKEN"}'></script>
```

### Sentry (frontend and backend errors)

The free Developer plan includes about 5K errors a month. For the backend, add `sentry-sdk` to `backend/requirements.in` and re-compile the locks (README, "Python dependencies"), then call `sentry_sdk.init(dsn=os.environ["SENTRY_DSN"], traces_sample_rate=0)` at the top of `main.py`; the FastAPI integration turns on automatically. For the frontend, `npm i @sentry/react` and call `Sentry.init({ dsn: import.meta.env.VITE_SENTRY_DSN })` in `main.tsx`. Keep `sendDefaultPii` off to match the privacy choices above. Sentry gives you alerting and history across restarts, which the in-memory buffers can't.

### Grafana Cloud (traces, optional)

The free tier includes 50 GB of traces a month. Install the optional packages and set three env vars:

```bash
pip install -r requirements-otel.txt   # runtime deps + OTel, all hashed
```

```
OTEL_EXPORTER_OTLP_ENDPOINT=https://otlp-gateway-prod-<region>.grafana.net/otlp
OTEL_EXPORTER_OTLP_HEADERS=Authorization=Basic <base64 of instanceId:token>
OTEL_SERVICE_NAME=wheredid-api
```

The OTel SDK and exporter are imported lazily and aren't in `requirements.txt` (FastAPI already brings in `opentelemetry-api`, so `requirements-otel.in` pins the SDK to the same version). If the endpoint is set but they're missing, the app logs one warning and runs normally. Every finished trace, including its Mongo spans, is replayed into OTel with its original timings and exported in the background. The Overview tab shows whether export is running.

### UptimeRobot (uptime ping)

UptimeRobot's free plan includes 50 monitors at 5-minute intervals. Production uses it as the keep-alive: an HTTP(s) monitor on `https://<your-api>/health` every 5 minutes, plus a Keyword monitor on `/ready` every 30 minutes (see [deploy.md step 3](deploy.md#3-keep-alive-uptimerobot-free)). One free service kept awake all month stays within Render's 750 free hours, but a second awake service in the same workspace would not.

## For developers

- **Add a span:** `from app.observability import span`, then `with span("thing", key=value): ...`. Outside a request it's a no-op unless you pass `root=True`.
- **Add a server-side event:** build a doc with `app.analytics.events.guess_doc` (or a new builder in that file), then call `app.analytics.store.writer.enqueue(doc, client_id=..., ip=..., user_agent=...)`. Use `app.observability.current_client()` for the identity fields.
- **Add a client-side event type:** add it to `CLIENT_EVENT_TYPES` and `validate_client_event` in `events.py`, then add a helper in `frontend/src/services/analytics.ts`.
- **Tests:** `backend/tests/test_observability.py`, `test_admin.py`, `test_analytics.py`, `test_daily_stats.py`, `test_daily_buckets.py` and `test_saved_traces.py`. They use an in-memory fake collection with a tiny aggregation evaluator (`tests/obs_helpers.py`), so no Mongo or network is needed.

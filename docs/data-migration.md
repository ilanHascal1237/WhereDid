# Data and hosting migrations

What to carry over, and what to check, when the backend plan, the backend host, the database or the frontend domain changes.

## What lives where

| Thing | Lives in | Survives a backend move? |
| --- | --- | --- |
| Players, daily-challenge history, analytics events | **MongoDB Atlas** (`wheredid` database) | Yes. The API holds no data of its own, so a new API instance just points at the same `MONGODB_URL`. |
| `MONGODB_URL`, `ADMIN_TOKEN` | Render env vars, copied in the Keychain (`wheredid-mongodb-url`, `wheredid-admin-token`) | Only if you set them on the new host. |
| `ROUND_TOKEN_SECRET`, `ANALYTICS_SALT` | Render env vars (`generateValue: true`), copied in the Keychain (`wheredid-round-token-secret`, `wheredid-analytics-salt`) | Only if you set them on the new host. See below. |
| Streaks, past Daily results, best scores, theme | **Each player's browser** (`localStorage`, keys `wheredid:*`) | Yes for backend moves. **No if the frontend's domain changes:** `localStorage` belongs to one origin. |
| Rate-limit counters, admin logs and recent traces | API process memory | No, and that's fine. They reset on every restart anyway. |
| Saved traces (errors, slow requests, jobs) | MongoDB Atlas, `traces` collection, deleted after 14 days | Yes, with the database. Safe to drop; nothing depends on them. |

### Secrets to carry over

Read them from the Keychain (`security find-generic-password -s <name> -w`) and paste them straight into the new host's dashboard. Don't echo them into a terminal you're sharing or a log.

- **`MONGODB_URL`**: required. Without it production refuses to start.
- **`ROUND_TOKEN_SECRET`**: required in production (at least 32 characters). A *new* value only breaks rounds already in progress, but carrying it over means nobody notices the move.
- **`ADMIN_TOKEN`**: at least 32 characters, or production refuses to start.
- **`ANALYTICS_SALT`**: if it changes, the anonymous player hash changes, so the same player counts twice in the admin stats and the Daily's "players today" count on the day of the switch. If it's missing completely, the API makes one and keeps it in Mongo, which is also stable. Carry it over anyway.
- The non-secret settings are in `render.yaml` (`APP_ENV`, `GAME_TZ`, `FRONTEND_URL`, `CLIENT_IP_HEADER`, and the rest). A host without Blueprints needs them set by hand. `render.yaml` is the source of truth; the table in `docs/deploy.md`, step 2, mirrors it.

## Before any change

1. **Take a backup** and check it restores (`docs/backups.md`): `backend/scripts/backup_db.sh`, then a `mongorestore` into a scratch database.
2. **Note the current state**, to compare afterwards:
   ```bash
   API=https://wheredid-api.onrender.com
   curl -fsS $API/ready; echo                                   # player count
   curl -fsS "$API/game/daily-challenge?difficulty=easy" | head -c 200; echo   # today's player
   ```
3. Pick a quiet time: not within an hour of midnight US Eastern (the daily rollover) or during the weekly ESPN sync.

## Scenario A: upgrade the Render plan (free to paid)

Same service, same URL, same env vars. **No data copy and no frontend change.**

1. Render > `wheredid-api` > **Settings > Instance type**, then pick the plan. Render redeploys.
2. If you change `plan:` in `render.yaml` as well, push it through the usual PR so the Blueprint matches the dashboard.
3. A paid instance doesn't sleep, so the UptimeRobot keep-alive becomes optional. Keep the monitors for alerting.
4. Verify with the [common checks](#verification-after-any-change).

## Scenario B: move the backend to another host (Railway, Fly.io, a VPS)

The data stays in Atlas. **No data copy.** The API URL changes, so the frontend has to be rebuilt.

1. Create the service from `backend/Dockerfile` (build context `backend/`), in or near AWS us-east-1 so it stays close to Atlas. Run one worker; the Dockerfile's `CMD` already does.
2. Set every env var from [Secrets to carry over](#secrets-to-carry-over), plus the non-secret ones from `render.yaml`. Use the host's port variable if it isn't `PORT`.
3. **Client IP header:** `CF-Connecting-IP` is specific to Render's Cloudflare edge. Find out what the new host sends, set `CLIENT_IP_HEADER` or `TRUSTED_PROXY_HOPS` to match, and redo `docs/deploy.md`, step 6. If you get it wrong, every player shares one rate-limit bucket.
4. **Atlas network access** is `0.0.0.0/0`, so the new host can connect. If you ever switched to an allowlist, add the new host's outbound IPs first.
5. Check the new API directly (`/health`, `/ready`, a daily) **before** pointing the site at it.
6. **Frontend:**
   - Add the new API origin to `connect-src` in `frontend/public/_headers`, and merge it.
   - In Cloudflare Pages, set `VITE_API_URL` to the new URL for Production and Preview, then **Retry deployment**.

   The frontend domain doesn't change, so streaks are untouched.
7. Point the UptimeRobot monitors at the new URL.
8. Leave the Render service running for a day as a fallback, then suspend it. Don't run both for long: they both run the ESPN sync against the same database.

**Rollback:** set `VITE_API_URL` back to the Render URL and retry the Pages deployment.

## Scenario C: change the database (Atlas M0 to a paid tier, or a new cluster)

This is the **only** case that needs a data copy.

- **Upgrading the same cluster in place** (Atlas > cluster > **Edit configuration**, M0 to M10 or higher) keeps the data and the connection string. Nothing to copy. Paid tiers include snapshots, which makes the backup script optional.
- **Moving to a new cluster or project:**
  1. Take a fresh backup (see [Before any change](#before-any-change)).
  2. On the new cluster, create `wheredid-app` (`readWrite@wheredid`) and `wheredid-backup` (`read@wheredid`), and set up network access as in `docs/deploy.md`, step 1.
  3. Restore with a temporary user that can write:
     ```bash
     mongorestore --uri "$NEW_ADMIN_URI" --gzip --archive=<latest archive>
     ```
  4. Compare document counts in `players`, `daily_challenges` and `events` between the old and new clusters.
  5. Update `MONGODB_URL` on the backend and in the Keychain (`wheredid-mongodb-url`), and the backup user's URI (`wheredid-mongodb-backup`). Render redeploys when the env var changes.
  6. The API recreates indexes on startup (`MongoDB indexes ensured` in the logs).
  7. Keep the old cluster, untouched, for a week before deleting it.

  Analytics events written between the backup and the switch are lost. If that matters, take the backup right before the switch.

## Scenario D: change the frontend domain (custom domain, or a new Pages project)

There's no server data to copy, but **players lose their streaks and history.** `localStorage` from `wheredid.pages.dev` can't be read on another domain.

- **Keep `https://wheredid.pages.dev` working.** Add a custom domain to the *same* Pages project (`docs/deploy.md`, step 7) instead of moving to a new one, so returning players who still use the old URL keep their data.
- Don't redirect `wheredid.pages.dev` to the new domain until there's a way to carry streaks across, for example an export/import code in the app. That doesn't exist yet.
- Add the new origin to `FRONTEND_URL` in `render.yaml`, **keeping** `https://wheredid.pages.dev` in the list, and merge it.
- If the API also gets a custom domain, follow Scenario B, steps 6 and 7, for the new API URL.

## Verification after any change

- [ ] `curl -fsSI $API/health` returns 200 (HEAD, like UptimeRobot), and `curl -fsS $API/ready` returns 200 with the same player count as before.
- [ ] `curl -fsS "$API/game/daily-challenge?difficulty=easy"` returns **the same player as before the change**. A different player means the API is reading a different database, or `GAME_TZ` is different.
- [ ] The CORS preflight in `docs/deploy.md`, step 5, shows `access-control-allow-origin: https://wheredid.pages.dev`.
- [ ] The live JS bundle contains the expected API URL:
  ```bash
  curl -s https://wheredid.pages.dev/ | grep -oE 'assets/[^"]+\.js' | sort -u \
    | while read a; do curl -s "https://wheredid.pages.dev/$a" | grep -oE 'https://[a-z0-9.-]+\.onrender\.com|127\.0\.0\.1:8000'; done
  ```
- [ ] In a browser where you've played before, the streak and past results are still there, and today's daily loads with no CSP or CORS errors in the console.
- [ ] Play a Daily round to the end. That exercises round tokens, so it checks `ROUND_TOKEN_SECRET` too.
- [ ] The admin view (`/#admin`) accepts `ADMIN_TOKEN` and shows today's events.
- [ ] Logs show the real client IP (`docs/deploy.md`, step 6).
- [ ] UptimeRobot shows both monitors up.
- [ ] The next scheduled backup runs against the right cluster.

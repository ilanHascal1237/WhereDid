# Daily reminder push notifications

Players can opt in to one notification a day when the new Daily is up. No App Store app is involved: the website itself sends web push.

- **Android and computers:** works straight from the browser (Chrome, Edge, Firefox, Samsung Internet, Safari on Mac).
- **iPhone and iPad (iOS 16.4+):** only after the player adds WhereDid to the Home Screen from Safari's Share menu and opens it from there. The app walks them through it.

## The plan

1. **Make the site installable.** A web app manifest, home-screen icons (including Apple's touch icon) and a small service worker. This gives Android and desktop an "Install app" option and makes Add to Home Screen on iPhone open as a full-screen app.
2. **Show players how to add it to the Home Screen**, especially on iPhone, where push only works from the Home Screen app.
3. **Opt-in daily reminder.** The browser subscribes to push with our public VAPID key; the API stores the subscription with the player's time zone, chosen hour and streak, and an hourly scheduler asks the API to send to whoever is due.
4. **An in-app control** to turn reminders on and off and pick the time: a bell in the header opens the new Reminders tab. A one-line "Remind me" offer sits under the Daily result until the player turns reminders on or says no thanks.

### Defaults (all changeable)

| Setting | Default | Where to change it |
| --- | --- | --- |
| Reminder time | 9 AM in the player's own time zone. Players can pick 6 AM to 10 PM in the Reminders tab | `DEFAULT_HOUR` in `frontend/src/services/push.ts` and `backend/app/push/subscriptions.py` |
| Quiet hours | nothing sent from 10 PM local until the chosen hour | `QUIET_FROM` in `backend/app/push/reminders.py` |
| Skip days already played | yes | `is_due()` in `reminders.py` |
| Message | "New WhereDid Daily". With a live streak of 2 or more: "Keep your 5-day streak alive. Where did today's player go to college?" With a 1-day streak: "You won yesterday. Make it two in a row...". Otherwise: "Today's mystery player is up. Where did they go to college?" | `message()` in `reminders.py` |
| Tapping it | opens the site on Daily | `APP_PATH` in `reminders.py`, `public/sw.js` |
| Undelivered message lifetime | 12 hours (a phone that was off gets it if it comes back on within 12 hours, then never) | `DEFAULT_TTL` in `backend/app/push/webpush.py` |
| Scheduler | hourly at minute 7 (GitHub Actions) | `.github/workflows/push-reminders.yml` |

"Today" is the game date (midnight US Eastern), the same day the Daily uses. Far from US Eastern the reminder can arrive when the new Daily comes out rather than at the chosen hour. In Tokyo, for example, the Daily changes at 2 PM, so a 9 AM reminder goes out at 2 PM.

## How it works

```
Player taps the switch
  -> Notification.requestPermission()           (iOS needs a tap)
  -> pushManager.subscribe(VAPID public key)    -> push service gives an endpoint URL + keys
  -> POST /push/subscribe {subscription, timeZone, hour, streak, lastPlayedDate}
                                                -> Mongo push_subscriptions

After each Daily, and on each visit: POST /push/subscribe again (new streak, played today, time zone)

Every hour: GitHub Actions -> POST /push/send-due (Bearer PUSH_CRON_TOKEN)
  -> API picks subscriptions that are due -> encrypts and POSTs to each endpoint (FCM / Mozilla / Apple / WNS)
  -> phone shows it via public/sw.js -> tap opens /?mode=daily
```

### Frontend

- `public/manifest.webmanifest`, `public/icon-*.png`, `public/apple-touch-icon.png`, `public/icon.svg`: installable app.
- `public/sw.js`: service worker. Shows the notification and opens the game on tap. It has no fetch handler and caches nothing, so the site behaves exactly as before (no stale builds).
- `src/services/push.ts`: support detection (including "iPhone in a Safari tab"), subscribe, unsubscribe, test, and keeping the server's copy fresh.
- `src/services/install.ts`: Chrome/Edge's "Install app" prompt.
- `src/components/RemindersPanel.tsx`: the Reminders tab. `src/components/ReminderNudge.tsx`: the offer under the Daily result.
- The bell and the tab only appear when the API reports push as enabled (`GET /push/config`), so nothing shows until the keys are set on Render.

### Backend

- `app/push/webpush.py`: VAPID (RFC 8292) and payload encryption (RFC 8291, aes128gcm), using `cryptography` only. Tests decrypt its output with an independent implementation (`http_ece`).
- `app/push/subscriptions.py`: validation and storage. Only endpoints on the known push services (FCM, Mozilla, Apple, Windows) are accepted, so the API can't be made to POST to other hosts.
- `app/push/reminders.py`: who is due, what it says, sending in parallel. A 404/410 from a push service deletes the subscription; 5 other failures in a row delete it too.
- `app/routes/push.py`: `GET /push/config`, `POST /push/subscribe`, `POST /push/unsubscribe`, `POST /push/test` (3 in a burst, then 1 per 5 minutes per client), `POST /push/send-due` and `GET /push/stats` (both need `Authorization: Bearer <PUSH_CRON_TOKEN>`, with a lockout after 10 bad tokens).

### Stored data

One document per subscription in `push_subscriptions`: the endpoint and its keys, IANA time zone, reminder hour, streak count and last won date, last played and last reminded game dates, failure count and timestamps. No IP, user agent, name or account. The document id is a hash of the endpoint. Turning reminders off deletes the document.

## What the owner sets up

1. **VAPID keys.** Generate once and never change them: a new pair silently cuts off every existing subscriber until they turn reminders on again.
   ```bash
   cd backend && python scripts/generate_vapid_keys.py
   ```
   It prints `VAPID_PUBLIC_KEY=...` and `VAPID_PRIVATE_KEY=...`. Keep the private key in your password manager.
2. **Scheduler token.**
   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   ```
3. **Render** (wheredid-api > Environment): add `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` and `PUSH_CRON_TOKEN`. They're listed in `render.yaml` as `sync: false`, so a Blueprint sync also prompts for them. `VAPID_SUBJECT` is set in `render.yaml` to `https://wheredid.pages.dev` (push services, Apple in particular, want a contact URL or `mailto:`). Save, and Render restarts the API.
4. **GitHub** (repo Settings > Secrets and variables > Actions): add `PUSH_CRON_TOKEN` with the same value as on Render.
5. **Check it:**
   ```bash
   curl -fsS https://wheredid-api.onrender.com/push/config      # {"enabled":true,"publicKey":"B..."}
   ```
   Then run **Actions > Daily reminder push > Run workflow** once. A green run with `"checked": 0` (or more) means the token and keys line up.

Until steps 1 to 3 are done the feature is invisible: `/push/config` answers `enabled: false`, the app hides the bell, and the workflow prints a notice instead of failing.

Render only deploys `main`, so the reminder switch appears on wheredid.pages.dev (and the maxbranch preview, which calls the same API) once this is merged to `main` and the keys are set.

## Trying it on real phones

**Android (Chrome):**

1. Open https://wheredid.pages.dev, tap the bell, turn on **Daily reminder**, allow notifications.
2. Tap **Send a test notification**. It should arrive within a few seconds, even with Chrome in the background.
3. Tap the notification: WhereDid opens on Daily.
4. Optional: the browser menu should offer **Install app** (or the Reminders tab shows an **Install WhereDid** button).
5. Next morning: a reminder at 9 AM, unless you've already played. Win a Daily first and the next reminder mentions the streak.
6. Turn the switch off: no more reminders (try the test button before turning off, not after).

**iPhone (iOS 16.4 or later, Safari):**

1. Open https://wheredid.pages.dev in Safari, tap the bell. You should see the four Add to Home Screen steps, not a switch.
2. Share > Add to Home Screen > Add. Check the icon (green square with the W) and the name "WhereDid".
3. Open WhereDid from the Home Screen. It opens full screen with no Safari toolbar. The How to play dialog appears once (the Home Screen app has its own storage).
4. Tap the bell, turn on **Daily reminder**, tap **Allow**.
5. **Send a test notification**, then lock the phone: it should show on the Lock Screen.
6. Tap it: the Home Screen app opens on Daily.
7. Settings > Notifications should now list WhereDid. Turning it off there, then reopening the bell, shows the "blocked" message.

**Computer (Chrome, Edge, Firefox or Safari on Mac):** same as Android. On a Mac, notifications also need to be allowed for the browser in System Settings > Notifications.

## Known limits

- **iPhone Home Screen app storage is separate from Safari.** A player who adds WhereDid to the Home Screen starts with a fresh streak and stats there; their Safari history stays in Safari. A follow-up could add a "move my stats" code to copy progress across.
- **GitHub's scheduler can run late** (usually 5 to 15 minutes) and pauses schedules on a repo with no commits for 60 days. If precise timing matters, point a free cron service (for example cron-job.org) at `POST /push/send-due` with the same Bearer token.
- **Delivery isn't guaranteed.** Battery savers, Focus modes and push services can delay or drop a message. That's normal for web push.
- **Changing `GAME_TZ` or the reminder copy** needs no data migration. Changing the VAPID keys does need every player to turn reminders on again.

# Database backups

Atlas M0 (the free tier) has **no automatic backups or snapshots**. `backend/scripts/backup_db.sh` exports the production `wheredid` database with `mongodump`, to a folder on your own machine.

## What's at stake

| Collection | Can it be rebuilt? |
| --- | --- |
| `players` | Yes. The next ESPN sync recreates it (`python backend/scripts/sync_players.py`). |
| `daily_challenges` | **No.** It's the history of daily picks, which stops repeats within 120 days and keeps every past day's answer fixed. |
| `events` | **No.** These are the admin dashboard's game stats. They expire on their own (guess events after 30 days, the rest after 90; `ANALYTICS_TTL_DAYS`), so a backup is the only long-term copy. |

The archives hold no passwords or secrets. They do hold player names, college answers and anonymised game events. Treat them as private, and don't commit them or upload them anywhere public.

## One-time setup

1. **[YOU] Create a read-only Atlas user for backups.** In Atlas, go to **Database Access > Add New Database User**:
   - Username `wheredid-backup`, with a long generated password.
   - **Specific Privileges** > `read` @ `wheredid`, with **Collection** left blank (blank means every collection). If Database is left empty, Atlas shows "includes role that doesn't exist: @".

   This user can't change anything, so a leaked backup credential can't damage production. Don't reuse `wheredid-app`.
2. **[YOU] Install the MongoDB Database Tools**, which include `mongodump` and `mongorestore`. Skip this if `mongodump --version` already works. On macOS 12, Homebrew may say the `mongodb/brew` tap isn't trusted; run `brew trust --formula mongodb/brew/mongodb-database-tools` first.
   ```bash
   brew tap mongodb/brew && brew install mongodb-database-tools
   ```
3. **[YOU] Store the connection string in the macOS Keychain.** Get it from Atlas under **Connect > Drivers**, with the `wheredid-backup` password filled in. Then run:
   ```bash
   security add-generic-password -a "$USER" -s wheredid-mongodb-backup -w
   ```
   It prompts for the value, so the string never lands in your shell history. The script reads it from there. Alternatively, export `MONGODB_BACKUP_URL` for a single run.

## Running a backup

```bash
backend/scripts/backup_db.sh
```

- Writes `~/Backups/WhereDid/wheredid-<UTC timestamp>.archive.gz`, keeps the newest 12, and deletes older ones.
- Change these with `BACKUP_DIR=... KEEP=...`. The script refuses any backup folder inside the repo.
- The connection string goes to `mongodump` through a private temporary config file, never on the command line, so it doesn't show up in `ps`.
- A backup that fails, or produces an empty or corrupt archive, never replaces a good one.

## Schedule it (optional, weekly)

To have macOS run it every Sunday at 10:00, save this as `~/Library/LaunchAgents/com.wheredid.backup.plist`, with the path adjusted to your clone:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.wheredid.backup</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/YOU/Desktop/WhereDid/backend/scripts/backup_db.sh</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
  <key>StartCalendarInterval</key>
  <dict><key>Weekday</key><integer>0</integer><key>Hour</key><integer>10</integer><key>Minute</key><integer>0</integer></dict>
  <key>StandardOutPath</key><string>/tmp/wheredid-backup.log</string>
  <key>StandardErrorPath</key><string>/tmp/wheredid-backup.log</string>
</dict>
</plist>
```

Then load it with `launchctl load ~/Library/LaunchAgents/com.wheredid.backup.plist`. If the Mac is asleep at 10:00, the job runs when it wakes up. The first run may ask for permission to read the Keychain item: choose **Always Allow**.

Weekly with `KEEP=12` covers about three months, longer than any `events` TTL.

## Restoring

Always restore into a **scratch database** first, check it, and only then decide what to do with production.

```bash
mongorestore --uri "$ADMIN_URI" --gzip \
  --archive=~/Backups/WhereDid/wheredid-YYYYMMDDTHHMMSSZ.archive.gz \
  --nsFrom 'wheredid.*' --nsTo 'wheredid_restore.*'
```

- `$ADMIN_URI` must be a user that can write to the target database. `wheredid-backup` is read-only and can't restore. Create a temporary user for this, and delete it when you're done.
- To restore one collection into production, for example after `daily_challenges` was wiped, add `--nsInclude 'wheredid.daily_challenges'`, drop the `--nsFrom/--nsTo` rename, and use `--drop` only once you're sure.
- Restores were tested locally: a full restore into a scratch database matched the source's document counts in every collection.

## Why not GitHub Actions?

A scheduled workflow could run `mongodump`, but this repo is public: **any signed-in GitHub user can download a public repo's workflow artifacts**. Encrypting the artifact would fix that, at the cost of another secret to manage. Running the backup on the owner's machine is simpler and private. If you move to a paid Atlas tier later (M10+), its built-in snapshots make this script optional.

#!/usr/bin/env bash
# Back up the production `wheredid` database with mongodump.
#
# Atlas M0 has no automatic backups. Player data can be re-synced from
# ESPN, but the daily puzzle history (daily_challenges) and analytics
# (events) can't, so export them regularly. See docs/backups.md.
#
# Usage:
#   backend/scripts/backup_db.sh            # back up to ~/Backups/WhereDid
#   BACKUP_DIR=/Volumes/Drive/WhereDid KEEP=26 backend/scripts/backup_db.sh
#
# Connection string, first found wins (never pass it on the command line):
#   1. MONGODB_BACKUP_URL environment variable
#   2. macOS Keychain item with service "wheredid-mongodb-backup"
#      (security add-generic-password -a "$USER" -s wheredid-mongodb-backup -w)
# Use the read-only Atlas user `wheredid-backup` (read@wheredid), not the
# app's readWrite user.
set -euo pipefail

DB_NAME="${DB_NAME:-wheredid}"
BACKUP_DIR="${BACKUP_DIR:-$HOME/Backups/WhereDid}"
KEEP="${KEEP:-12}"
KEYCHAIN_SERVICE="wheredid-mongodb-backup"

die() { echo "backup_db: $*" >&2; exit 1; }

command -v mongodump >/dev/null || die "mongodump not found. Install it with: brew install mongodb-database-tools"
[[ "$KEEP" =~ ^[1-9][0-9]*$ ]] || die "KEEP must be a positive number, got '$KEEP'"

# Backups contain analytics and puzzle history: never write them into the repo.
# Resolve the path before creating anything: walk up to the nearest folder
# that exists, so a refused path is never created.
repo_root="$(cd "$(dirname "$0")/../.." && pwd -P)"
probe="$BACKUP_DIR"; rest=""
while [[ ! -d "$probe" ]]; do rest="/$(basename "$probe")$rest"; probe="$(dirname "$probe")"; done
backup_dir_abs="$(cd "$probe" && pwd -P)$rest"
case "$backup_dir_abs/" in
  "$repo_root"/*) die "BACKUP_DIR is inside the repository ($backup_dir_abs). Choose a folder outside it." ;;
esac
mkdir -p "$backup_dir_abs"
chmod 700 "$backup_dir_abs"

uri="${MONGODB_BACKUP_URL:-}"
if [[ -z "$uri" ]] && command -v security >/dev/null; then
  uri="$(security find-generic-password -s "$KEYCHAIN_SERVICE" -w 2>/dev/null || true)"
fi
[[ -n "$uri" ]] || die "no connection string. Set MONGODB_BACKUP_URL or add the Keychain item '$KEYCHAIN_SERVICE' (see docs/backups.md)."
[[ "$uri" == mongodb://* || "$uri" == mongodb+srv://* ]] || die "the connection string must start with mongodb:// or mongodb+srv://"

# Pass the URI through a private config file, not argv, so the password
# doesn't show up in `ps` or shell history. Removed on exit.
umask 077
config="$(mktemp -t wheredid-backup)"
trap 'rm -f "$config"' EXIT
printf 'uri: "%s"\n' "$uri" >"$config"
unset uri MONGODB_BACKUP_URL

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
archive="$backup_dir_abs/${DB_NAME}-${stamp}.archive.gz"
partial="$archive.partial"

echo "Backing up database '$DB_NAME' to $archive"
# --quiet would also hide the reason for a failure (e.g. "bad auth"), so keep
# mongodump's log and show its last lines only if it fails, with any
# credentials in a connection string masked.
if ! dump_log="$(mongodump --config="$config" --db="$DB_NAME" --archive="$partial" --gzip 2>&1)"; then
  rm -f "$partial"
  die "mongodump failed:
$(printf '%s\n' "$dump_log" | sed -E 's#(mongodb(\+srv)?://)[^@[:space:]]*@#\1***@#g' | tail -n 5)"
fi
gzip -t "$partial" || die "the archive failed its gzip integrity check; kept as $partial"
[[ -s "$partial" ]] || die "the archive is empty; kept as $partial"
mv "$partial" "$archive"
echo "Done: $(du -h "$archive" | cut -f1) written."

# Keep the newest $KEEP backups of this database.
old=()
while IFS= read -r f; do old+=("$f"); done < <(
  ls -1t "$backup_dir_abs/${DB_NAME}-"*.archive.gz 2>/dev/null | tail -n +"$((KEEP + 1))"
)
if ((${#old[@]})); then
  rm -f -- "${old[@]}"
  echo "Removed ${#old[@]} old backup(s); keeping the newest $KEEP."
fi

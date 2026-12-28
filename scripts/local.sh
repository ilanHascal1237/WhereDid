#!/usr/bin/env bash
# Run the whole app on this machine (site, API and MongoDB) with fictional
# players, for trying it by hand or for the e2e suite. Made for a fresh cloud
# container, but works on a Mac or Linux laptop too. See docs/testing.md,
# "Going through the app by hand".
#
#   scripts/local.sh up       install what's missing, then start everything
#   scripts/local.sh seed     wipe the local data and load the fixture again
#   scripts/local.sh status   what's running
#   scripts/local.sh down     stop what `up` started
#   scripts/local.sh e2e ...  run the Playwright suite (arguments are passed on)
#
# It only ever talks to MongoDB on 127.0.0.1, in the database wheredid_local_e2e.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STATE="$ROOT/.local" # logs, process ids and the browser's socket; git-ignored
PY="$ROOT/backend/venv/bin/python"
MONGO_CONTAINER=wheredid-local-mongo
API_PORT=8000
WEB_PORT=5173
LOCAL_ADMIN_TOKEN='local-admin-token-not-a-secret-0123456789'
mkdir -p -m 700 "$STATE"

say() { printf '%s\n' "$*"; }
die() { printf 'local.sh: %s\n' "$*" >&2; exit 1; }
port_open() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

wait_for() { # <what> <seconds> <command...>
  local what=$1 tries=$2; shift 2
  for _ in $(seq "$tries"); do "$@" >/dev/null 2>&1 && return 0; sleep 1; done
  die "$what did not start within ${tries}s (logs are in $STATE)"
}

# Settings for the API and the seed script. All are set explicitly, because a
# set variable wins over backend/.env, which could point at a real database.
backend_env() {
  env \
    APP_ENV=development \
    MONGODB_URL=mongodb://127.0.0.1:27017 DATABASE_NAME=wheredid_local_e2e MONGO_TIMEOUT_MS=3000 \
    AUTO_SYNC=false GAME_TZ=America/New_York \
    ADMIN_TOKEN="$LOCAL_ADMIN_TOKEN" \
    ROUND_TOKEN_SECRET=local-round-token-secret-0123456789abcdef0123456789 \
    FRONTEND_URL="http://127.0.0.1:$WEB_PORT" FRONTEND_URLS='' CORS_ORIGINS='' PORT="$API_PORT" \
    TRUST_PROXY_HEADERS=false CLIENT_IP_HEADER='' \
    ANALYTICS_ENABLED=true ANALYTICS_SALT=local-salt DAILY_STATS_MIN_PLAYERS=1 \
    TRACE_PERSIST_ENABLED=true TRACE_PERSIST_SLOW_MS=0 \
    LOG_LEVEL=INFO LOG_FORMAT=text \
    OTEL_EXPORTER_OTLP_ENDPOINT='' OTEL_EXPORTER_OTLP_HEADERS='' \
    "$@"
}

install_deps() {
  local req="$ROOT/backend/requirements-dev.txt" lock="$ROOT/frontend/package-lock.json"
  if [ ! -x "$PY" ]; then
    say "Creating backend/venv (Python 3.15)"
    if command -v uv >/dev/null; then uv venv -q --python 3.15 "$ROOT/backend/venv"
    elif command -v python3.15 >/dev/null; then python3.15 -m venv "$ROOT/backend/venv"
    else die "needs uv or python3.15"; fi
  fi
  if ! cmp -s "$req" "$ROOT/backend/venv/.installed-requirements"; then
    say "Installing backend packages"
    if command -v uv >/dev/null; then uv pip install -q --python "$PY" --require-hashes -r "$req"
    else "$PY" -m pip install -q --require-hashes -r "$req"; fi
    cp "$req" "$ROOT/backend/venv/.installed-requirements"
  fi
  if ! cmp -s "$lock" "$ROOT/frontend/node_modules/.installed-lock"; then
    say "Installing frontend packages"
    (cd "$ROOT/frontend" && npm ci --no-audit --no-fund --loglevel=error)
    cp "$lock" "$ROOT/frontend/node_modules/.installed-lock"
  fi
}

start_mongo() {
  port_open 27017 && return 0
  command -v docker >/dev/null || die "nothing is listening on 127.0.0.1:27017 and Docker isn't installed"
  if ! docker info >/dev/null 2>&1; then
    # A cloud container has Docker but no running daemon.
    { [ "$(id -u)" = 0 ] && command -v dockerd >/dev/null; } || die "start Docker first"
    say "Starting Docker"
    nohup dockerd >"$STATE/dockerd.log" 2>&1 &
    wait_for Docker 30 docker info
  fi
  say "Starting MongoDB"
  docker start "$MONGO_CONTAINER" >/dev/null 2>&1 ||
    docker run -d --name "$MONGO_CONTAINER" -p 127.0.0.1:27017:27017 mongo:7 >/dev/null
  wait_for MongoDB 30 docker exec "$MONGO_CONTAINER" mongosh --quiet --eval 'db.runCommand({ping: 1})'
}

seed() { (cd "$ROOT/backend" && backend_env "$PY" scripts/seed_e2e.py); }

seeded_today() { # false when empty, or when the fixture's Daily dates have passed
  (cd "$ROOT/backend" && backend_env "$PY" - <<'PY'
import os, sys
from datetime import datetime
from zoneinfo import ZoneInfo
from pymongo import MongoClient
today = datetime.now(ZoneInfo(os.environ["GAME_TZ"])).date().isoformat()
db = MongoClient(os.environ["MONGODB_URL"])[os.environ["DATABASE_NAME"]]
sys.exit(0 if db.daily_challenges.find_one({"date": today}) and db.players.find_one() else 1)
PY
  )
}

running() { [ -s "$STATE/$1.pid" ] && kill -0 "$(cat "$STATE/$1.pid")" 2>/dev/null; }

start() { # <name> <port> <command...>, in its own process group so `down` stops all of it
  local name=$1 port=$2; shift 2
  running "$name" && return 0
  port_open "$port" && die "port $port is already in use, so the $name can't start"
  set -m
  # Not nohup, which can't run a shell function such as backend_env.
  (trap '' HUP; "$@") >"$STATE/$name.log" 2>&1 </dev/null &
  echo $! >"$STATE/$name.pid"
  set +m
}

stop() {
  if running "$1"; then kill -- "-$(cat "$STATE/$1.pid")" 2>/dev/null || true; fi
  : >"$STATE/$1.pid"
}

up() {
  install_deps
  start_mongo
  seeded_today || seed
  cd "$ROOT/backend"
  start api "$API_PORT" backend_env "$PY" -m uvicorn main:app --host 127.0.0.1 --port "$API_PORT" --reload
  cd "$ROOT/frontend"
  start site "$WEB_PORT" env VITE_API_URL="http://127.0.0.1:$API_PORT" npx vite --host 127.0.0.1 --port "$WEB_PORT" --strictPort
  wait_for "the API" 30 curl -fsS --noproxy 127.0.0.1 "http://127.0.0.1:$API_PORT/health"
  wait_for "the site" 30 curl -fsS --noproxy 127.0.0.1 "http://127.0.0.1:$WEB_PORT/"
  status
}

status() {
  local name
  for name in api site; do
    if running "$name"; then say "$name: running (log: $STATE/$name.log)"; else say "$name: stopped"; fi
  done
  if port_open 27017; then say "mongodb: running"; else say "mongodb: stopped"; fi
  say "Site:   http://127.0.0.1:$WEB_PORT"
  say "Admin:  http://127.0.0.1:$WEB_PORT/#admin (token: $LOCAL_ADMIN_TOKEN)"
  say "Browse: node scripts/browse.mjs help"
}

# Cloud containers come with a Chromium that is often a different build from the
# one the project's Playwright looks for. Give Playwright a folder with the
# names it expects, pointing at that Chromium.
use_preinstalled_chromium() {
  local base=/opt/pw-browsers rev
  [ -e "$base/chromium" ] || return 0
  rev=$(cd "$ROOT/frontend" && node -p 'require("./node_modules/playwright-core/browsers.json").browsers.find(b => b.name === "chromium").revision')
  [ -d "$base/chromium-$rev" ] && return 0
  mkdir -p "$STATE/browsers"
  ln -sfn "$(dirname "$(dirname "$(readlink "$base/chromium")")")" "$STATE/browsers/chromium-$rev"
  ln -sfn "$(dirname "$(dirname "$(readlink "$base/chromium_headless_shell")")")" "$STATE/browsers/chromium_headless_shell-$rev"
  export PLAYWRIGHT_BROWSERS_PATH="$STATE/browsers"
}

e2e() {
  install_deps
  start_mongo
  use_preinstalled_chromium
  cd "$ROOT/frontend"
  E2E_MONGODB_URL=mongodb://127.0.0.1:27017 E2E_PYTHON="$PY" npm run test:e2e -- "$@"
}

down() {
  if [ -S "$STATE/browser.sock" ]; then node "$ROOT/scripts/browse.mjs" quit >/dev/null 2>&1 || true; fi
  stop site
  stop api
  if command -v docker >/dev/null; then docker stop "$MONGO_CONTAINER" >/dev/null 2>&1 || true; fi
  say "Stopped"
}

case "${1:-}" in
  up) up ;;
  seed) start_mongo; seed ;;
  status) status ;;
  down) down ;;
  e2e) shift; e2e "$@" ;;
  *) sed -n '2,14s/^# \{0,1\}//p' "${BASH_SOURCE[0]}"; exit 1 ;;
esac

/**
 * Settings shared by playwright.config.ts, the global setup (seeding) and the
 * tests. Everything has a default that works in CI; override with env vars
 * locally (see docs/testing.md).
 */
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
export const FRONTEND_DIR = path.resolve(here, '..')
export const BACKEND_DIR = path.resolve(FRONTEND_DIR, '..', 'backend')

export const API_PORT = Number(process.env.E2E_API_PORT || 8200)
export const WEB_PORT = Number(process.env.E2E_WEB_PORT || 4273)
export const API_URL = `http://127.0.0.1:${API_PORT}`
export const WEB_URL = `http://127.0.0.1:${WEB_PORT}`

export const ADMIN_TOKEN = 'e2e-admin-token-not-a-secret-0123456789'
export const GAME_TZ = 'America/New_York'

// Daily reminder push (backend/app/push). A throwaway key pair made for the
// tests with backend/scripts/generate_vapid_keys.py: not a secret, never
// used anywhere real.
export const VAPID_PUBLIC_KEY =
  'BAiqAgdTaqmKiKgGn5HeD1IQfni8GCpdedZcUnoHWRGB_claUbr9Qp3Sjlhin2QIsQqcLujxLPoMHkcuqDMeZvg'
const VAPID_PRIVATE_KEY = 'KJqk_dXz7Zn__lFs8fs9fJSYIu722yeI0cWIV8mC_ac'

const databaseName = process.env.E2E_DATABASE_NAME || 'wheredid_e2e'
if (!databaseName.endsWith('_e2e')) {
  // The seed script refuses too; failing here gives a clearer message.
  throw new Error(`E2E_DATABASE_NAME must end in _e2e, got ${databaseName}`)
}

/** Python with backend/requirements.txt installed. */
export function pythonBin(): string {
  if (process.env.E2E_PYTHON) return process.env.E2E_PYTHON
  const venv = path.join(BACKEND_DIR, 'venv', 'bin', 'python')
  return fs.existsSync(venv) ? venv : 'python3'
}

/**
 * Environment for the e2e API and the seed script. Values that backend/.env
 * might otherwise supply (load_dotenv never overrides a set variable) are
 * pinned explicitly, so a developer's .env can't leak in.
 */
export function backendEnv(): Record<string, string> {
  return {
    ...(process.env as Record<string, string>),
    APP_ENV: 'development',
    MONGODB_URL: process.env.E2E_MONGODB_URL || process.env.MONGODB_URL || 'mongodb://127.0.0.1:27017',
    DATABASE_NAME: databaseName,
    MONGO_TIMEOUT_MS: '3000',
    AUTO_SYNC: 'false',
    ADMIN_TOKEN,
    ROUND_TOKEN_SECRET: 'e2e-round-token-secret-0123456789abcdef0123456789abcdef',
    GAME_TZ,
    FRONTEND_URL: WEB_URL,
    FRONTEND_URLS: '',
    CORS_ORIGINS: '',
    PORT: String(API_PORT),
    // The whole suite plays from one IP; the limiter is unit-tested.
    GUESS_RATE_LIMIT_PER_MINUTE: '0',
    // App-wide limits (backend/app/security.py) are unit-tested too; set high
    // so the suite's many page loads from one IP never trip them.
    RATE_LIMIT_PER_MINUTE: '100000',
    HEAVY_RATE_LIMIT_PER_MINUTE: '100000',
    TRUST_PROXY_HEADERS: 'false',
    CLIENT_IP_HEADER: '',
    ANALYTICS_ENABLED: 'true',
    ANALYTICS_SALT: 'e2e-salt',
    // Save every trace to Mongo (not just errors and slow ones) so the
    // admin's Saved traces view has rows to show.
    TRACE_PERSIST_ENABLED: 'true',
    TRACE_PERSIST_SLOW_MS: '0',
    TRACE_PERSIST_MAX_PER_HOUR: '100000',
    LOG_LEVEL: 'INFO',
    LOG_FORMAT: 'text',
    // Never export traces anywhere during tests.
    OTEL_EXPORTER_OTLP_ENDPOINT: '',
    OTEL_EXPORTER_OTLP_HEADERS: '',
    PYTHONUNBUFFERED: '1',
    // Test-only: lets a request set the API's game date with X-Test-Game-Date,
    // so the rollover test can play the next day (backend/app/testclock.py).
    // The API refuses to start with it in production.
    ALLOW_TEST_GAME_DATE: 'true',
    // Test-only: no server cache for GET /game/daily-stats (normally 60 s), so
    // the "players today" test sees a new finish (backend/main.py). Refused
    // in production too.
    TEST_DAILY_STATS_CACHE_SECONDS: '0',
    // The "players today" line normally waits for 10 players; the test only
    // makes two.
    DAILY_STATS_MIN_PLAYERS: '1',
    // Push on, so the reminder switch shows. Tests stub the browser's push
    // service, so nothing is ever sent to a real one.
    VAPID_PUBLIC_KEY,
    VAPID_PRIVATE_KEY,
    VAPID_SUBJECT: 'mailto:e2e@example.com',
    PUSH_CRON_TOKEN: '',
    PUSH_WRITE_RATE_LIMIT_PER_MINUTE: '0',
  }
}

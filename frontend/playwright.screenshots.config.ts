import os from 'node:os'
import { defineConfig, devices } from '@playwright/test'
import { BACKEND_DIR, GAME_TZ, pythonBin } from './e2e/env'

/**
 * Regenerates the README screenshots in images/ (npm run screenshots).
 *
 * Unlike the e2e suite, this uses real data: the API starts with an empty
 * database and AUTO_SYNC=true, so it pulls current NBA and NFL rosters from
 * ESPN (about 15 seconds) and player headshots and college logos load from
 * ESPN as they do in production. You only need a MongoDB to point it at.
 * See docs/testing.md, "Screenshots".
 */

const API_PORT = Number(process.env.SHOTS_API_PORT || 8210)
const WEB_PORT = Number(process.env.SHOTS_WEB_PORT || 4283)
export const SHOTS_API_URL = `http://127.0.0.1:${API_PORT}`
const WEB_URL = `http://127.0.0.1:${WEB_PORT}`

const databaseName = process.env.SHOTS_DATABASE_NAME || 'wheredid_shots'

// Same fallback as playwright.config.ts: bundled Chromium needs macOS 13+.
const oldMac = process.platform === 'darwin' && Number(os.release().split('.')[0]) < 22
const channel = process.env.PLAYWRIGHT_CHANNEL || (oldMac ? 'chrome' : undefined)

export default defineConfig({
  testDir: './screenshots',
  testMatch: '**/*.shots.ts',
  // Separate from the e2e suite's test-results/, so both can run at once.
  outputDir: 'test-results-shots',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  // Per test. The ESPN sync wait has its own, longer timeout (beforeAll).
  timeout: 60_000,
  expect: { timeout: 15_000 },
  reporter: [['list']],
  use: {
    ...devices['Desktop Chrome'],
    channel,
    baseURL: WEB_URL,
    // Phone-sized, at 2x, like the earlier images/ui-pass shots.
    viewport: { width: 420, height: 900 },
    deviceScaleFactor: 2,
    timezoneId: GAME_TZ,
    locale: 'en-US',
    colorScheme: 'light',
    reducedMotion: 'reduce',
    trace: 'retain-on-failure',
  },
  webServer: [
    {
      name: 'api',
      command: `"${pythonBin()}" -m uvicorn main:app --host 127.0.0.1 --port ${API_PORT} --no-access-log`,
      cwd: BACKEND_DIR,
      env: {
        ...(process.env as Record<string, string>),
        APP_ENV: 'development',
        MONGODB_URL: process.env.SHOTS_MONGODB_URL || process.env.MONGODB_URL || 'mongodb://127.0.0.1:27017',
        DATABASE_NAME: databaseName,
        AUTO_SYNC: 'true',
        GAME_TZ,
        FRONTEND_URL: WEB_URL,
        FRONTEND_URLS: '',
        CORS_ORIGINS: '',
        PORT: String(API_PORT),
        // Values a developer's backend/.env might otherwise supply are pinned
        // (load_dotenv never overrides a set variable), as in e2e/env.ts.
        ROUND_TOKEN_SECRET: 'screenshots-round-token-secret-0123456789abcdef0123',
        GUESS_RATE_LIMIT_PER_MINUTE: '0',
        RATE_LIMIT_PER_MINUTE: '100000',
        HEAVY_RATE_LIMIT_PER_MINUTE: '100000',
        TRUST_PROXY_HEADERS: 'false',
        CLIENT_IP_HEADER: '',
        // Screenshots are for people, not analytics.
        ANALYTICS_ENABLED: 'false',
        LOG_FORMAT: 'text',
        OTEL_EXPORTER_OTLP_ENDPOINT: '',
        OTEL_EXPORTER_OTLP_HEADERS: '',
        PYTHONUNBUFFERED: '1',
      },
      url: `${SHOTS_API_URL}/health`,
      reuseExistingServer: !!process.env.SHOTS_REUSE_SERVERS,
      timeout: 60_000,
      stdout: 'ignore',
      stderr: 'pipe',
    },
    {
      name: 'web',
      command: `npx vite build --outDir dist-shots --emptyOutDir && npx vite preview --outDir dist-shots --host 127.0.0.1 --port ${WEB_PORT} --strictPort`,
      env: { ...(process.env as Record<string, string>), VITE_API_URL: SHOTS_API_URL },
      url: WEB_URL,
      reuseExistingServer: !!process.env.SHOTS_REUSE_SERVERS,
      timeout: 120_000,
      stdout: 'ignore',
      stderr: 'pipe',
    },
  ],
})

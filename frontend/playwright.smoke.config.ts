import os from 'node:os'
import { defineConfig, devices } from '@playwright/test'
import { SITE_URL } from './smoke/env'

/**
 * Post-deploy smoke test: checks the LIVE site and API (production by
 * default), read-only. Run by .github/workflows/smoke.yml after each deploy
 * and daily, or by hand with `npm run test:smoke`. See docs/ci.md.
 *
 * Separate from playwright.config.ts on purpose: no local servers, no seeded
 * database, and the normal e2e suite (testDir ./e2e) never picks these up.
 */

const CI = !!process.env.CI

// Same fallback as playwright.config.ts: bundled Chromium needs macOS 13+.
const oldMac = process.platform === 'darwin' && Number(os.release().split('.')[0]) < 22
const channel = process.env.PLAYWRIGHT_CHANNEL || (oldMac ? 'chrome' : undefined)

export default defineConfig({
  testDir: './smoke',
  testMatch: '**/*.smoke.ts',
  outputDir: 'test-results-smoke',
  // In order, one at a time: the first test wakes the free Render instance,
  // and production only sees a handful of requests.
  fullyParallel: false,
  workers: 1,
  forbidOnly: CI,
  // No retries: the API wake-up already waits, and a flaky production is
  // worth hearing about.
  retries: 0,
  // Per test. The wake-up test sets its own, longer timeout.
  timeout: 60_000,
  expect: { timeout: 20_000 },
  reporter: CI ? [['list'], ['github']] : [['list']],
  use: {
    ...devices['Desktop Chrome'],
    channel,
    baseURL: SITE_URL,
    // The game day follows GAME_TZ on the server.
    timezoneId: 'America/New_York',
    locale: 'en-US',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    // Marks these requests in logs as the smoke test, not a player.
    userAgent: `${devices['Desktop Chrome'].userAgent} WhereDid-smoke-test`,
  },
})

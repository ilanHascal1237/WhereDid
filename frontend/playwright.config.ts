import os from 'node:os'
import { defineConfig, devices } from '@playwright/test'
import { API_PORT, API_URL, BACKEND_DIR, GAME_TZ, WEB_PORT, WEB_URL, backendEnv, pythonBin } from './e2e/env'

/**
 * End-to-end tests: the built frontend (vite preview) against the real
 * FastAPI backend and a real MongoDB database (wheredid_e2e), seeded with
 * the fixed dataset in e2e/fixtures/seed.json. See docs/testing.md.
 */

const CI = !!process.env.CI

// Playwright's bundled Chromium needs macOS 13+. On older Macs fall back to
// the installed Google Chrome; PLAYWRIGHT_CHANNEL overrides either way.
const oldMac = process.platform === 'darwin' && Number(os.release().split('.')[0]) < 22
const channel = process.env.PLAYWRIGHT_CHANNEL || (oldMac ? 'chrome' : undefined)

export default defineConfig({
  testDir: './e2e',
  testMatch: '**/*.spec.ts',
  globalSetup: './e2e/global-setup.ts',
  fullyParallel: true,
  forbidOnly: CI,
  // No retries on purpose: a flaky test is a bug to fix, not to hide.
  retries: 0,
  workers: CI ? 2 : undefined,
  timeout: 30_000,
  expect: { timeout: 7_000 },
  reporter: CI
    ? [['list'], ['github'], ['html', { open: 'never' }]]
    : [['list'], ['html', { open: 'never' }]],
  use: {
    baseURL: WEB_URL,
    channel,
    // Same zone as the server's GAME_TZ, so the browser's "today" matches
    // the server's game date.
    timezoneId: GAME_TZ,
    locale: 'en-US',
    colorScheme: 'light',
    // Transitions off, so axe measures resting colours rather than a frame
    // partway through a hover/background transition (see e2e/a11y.spec.ts).
    reducedMotion: 'reduce',
    permissions: ['clipboard-read', 'clipboard-write'],
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [
    {
      name: 'desktop',
      use: { ...devices['Desktop Chrome'], channel },
    },
    {
      name: 'mobile',
      use: {
        ...devices['Pixel 5'],
        channel,
        viewport: { width: 360, height: 740 },
        screen: { width: 360, height: 740 },
      },
    },
  ],
  webServer: [
    {
      name: 'api',
      command: `"${pythonBin()}" -m uvicorn main:app --host 127.0.0.1 --port ${API_PORT} --no-access-log`,
      cwd: BACKEND_DIR,
      env: backendEnv(),
      url: `${API_URL}/health`,
      reuseExistingServer: !!process.env.E2E_REUSE_SERVERS,
      timeout: 60_000,
      stdout: 'ignore',
      stderr: 'pipe',
    },
    {
      name: 'web',
      // Built into its own folder so it never clobbers a normal `npm run build`.
      command: `${process.env.E2E_SKIP_BUILD ? '' : 'npx vite build --outDir dist-e2e --emptyOutDir && '}npx vite preview --outDir dist-e2e --host 127.0.0.1 --port ${WEB_PORT} --strictPort`,
      env: { ...(process.env as Record<string, string>), VITE_API_URL: API_URL },
      url: WEB_URL,
      reuseExistingServer: !!process.env.E2E_REUSE_SERVERS,
      timeout: 120_000,
      stdout: 'ignore',
      stderr: 'pipe',
    },
  ],
})

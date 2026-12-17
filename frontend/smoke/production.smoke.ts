import fs from 'node:fs'
import { test, expect } from '@playwright/test'
import { API_URL, EXPECTED_COMMIT, REQUIRE_VERSION, SITE_URL, gameToday } from './env'

/**
 * Read-only checks against the live deploy: only GET, HEAD and OPTIONS reach
 * the servers. The one write the page would make, the daily_start analytics
 * event (POST /events), is answered in the browser instead, so smoke runs
 * never count as players. They run in order (playwright.smoke.config.ts).
 */

const SITE_ORIGIN = new URL(SITE_URL).origin
const API_ORIGIN = new URL(API_URL).origin

/** The server's game date is today or, right at midnight, yesterday. */
function expectGameDate(date: unknown, before: string) {
  expect([before, gameToday()]).toContain(date)
}

test.describe('API', () => {
  test('wakes up and /health answers GET and HEAD', async ({ request }) => {
    // The free Render instance sleeps when idle and takes 30-60 s to wake.
    test.setTimeout(180_000)
    await expect
      .poll(
        async () => {
          try {
            return (await request.get(`${API_URL}/health`, { timeout: 30_000 })).status()
          } catch {
            return 0
          }
        },
        { timeout: 150_000, intervals: [5_000, 10_000] }
      )
      .toBe(200)

    const res = await request.get(`${API_URL}/health`)
    expect(res.status()).toBe(200)
    expect(await res.json()).toEqual({ status: 'healthy' })
    // Uptime monitors send HEAD.
    expect((await request.head(`${API_URL}/health`)).status()).toBe(200)
  })

  test('/ready reports the database up, players synced and today as the game date', async ({ request }) => {
    const before = gameToday()
    const res = await request.get(`${API_URL}/ready`)
    const body = await res.json()
    expect(res.status(), JSON.stringify(body)).toBe(200)
    expect(body).toMatchObject({ status: 'ready', database: 'ok', gameTimeZone: 'America/New_York' })
    expect(body.players).toBeGreaterThan(1000)
    expectGameDate(body.gameDate, before)
  })

  test('CORS lets the site call the API, and nobody else', async ({ request }) => {
    const preflight = (origin: string) =>
      request.fetch(`${API_URL}/game/daily-challenge`, {
        method: 'OPTIONS',
        headers: { Origin: origin, 'Access-Control-Request-Method': 'GET' },
      })

    const allowed = await preflight(SITE_ORIGIN)
    expect(allowed.status()).toBe(200)
    expect(allowed.headers()['access-control-allow-origin']).toBe(SITE_ORIGIN)

    const other = await preflight('https://smoke-test.invalid')
    expect(other.headers()['access-control-allow-origin']).toBeUndefined()
  })
})

test.describe('Site', () => {
  test('serves the app with the security headers from public/_headers', async ({ request }) => {
    const res = await request.get(`${SITE_URL}/`)
    expect(res.status()).toBe(200)
    expect(res.headers()['content-type']).toContain('text/html')
    expect(await res.text()).toContain('<div id="root">')

    // The CSP the site serves is exactly the one in this commit's _headers,
    // and it lets the page call the API.
    const headersFile = fs.readFileSync(new URL('../public/_headers', import.meta.url), 'utf8')
    const csp = /^\s*Content-Security-Policy:\s*(.+)$/m.exec(headersFile)?.[1].trim()
    expect(csp, 'CSP line in public/_headers').toBeTruthy()
    expect(res.headers()['content-security-policy']).toBe(csp)
    const connectSrc = csp!
      .split(';')
      .map((d) => d.trim().split(/\s+/))
      .find(([name]) => name === 'connect-src')
    expect(connectSrc, 'connect-src names the API').toContain(API_ORIGIN)
    expect(res.headers()['strict-transport-security']).toContain('max-age=')
    expect(res.headers()['x-content-type-options']).toBe('nosniff')
    expect(res.headers()['x-frame-options']).toBe('DENY')
  })

  test('version.json names the deployed commit', async ({ request }) => {
    const res = await request.get(`${SITE_URL}/version.json`)
    expect(res.status()).toBe(200)
    const isJson = (res.headers()['content-type'] ?? '').includes('application/json')
    // Before the first deploy with version.json, Pages answers with the app
    // page instead. Only the workflow (or SMOKE_EXPECT_COMMIT) insists on it.
    test.skip(!isJson && !REQUIRE_VERSION && !EXPECTED_COMMIT, 'version.json is not deployed yet')
    expect(isJson, 'version.json is missing (the app page came back)').toBe(true)
    const { commit } = await res.json()
    test.info().annotations.push({ type: 'live commit', description: String(commit) })
    expect(commit).toMatch(/^[0-9a-f]{40}$/)
    if (EXPECTED_COMMIT) expect(commit).toBe(EXPECTED_COMMIT)
  })

  test("loads today's Daily with every API call 2xx and no console errors", async ({ page, context }) => {
    const problems: string[] = []
    const apiCalls: string[] = []
    const before = gameToday()

    await context.addInitScript(() => {
      try {
        window.localStorage.setItem('wheredid:seenHelp', 'true')
      } catch {
        // storage blocked: the help dialog shows, which doesn't block the board
      }
    })
    // Keep the smoke test out of the player analytics: answer the
    // fire-and-forget POST /events here instead of sending it.
    await context.route(`${API_ORIGIN}/events`, (route) =>
      route.fulfill({ status: 204, headers: { 'Access-Control-Allow-Origin': SITE_ORIGIN } })
    )

    page.on('console', (msg) => {
      if (msg.type() === 'error') problems.push(`console error: ${msg.text()}`)
    })
    page.on('pageerror', (err) => problems.push(`page error: ${err}`))
    page.on('requestfailed', (req) => {
      problems.push(`request failed: ${req.method()} ${req.url()} (${req.failure()?.errorText})`)
    })
    page.on('request', (req) => {
      const { hostname } = new URL(req.url())
      if (hostname === 'localhost' || hostname === '127.0.0.1') {
        problems.push(`request to a local address (VITE_API_URL not set at build?): ${req.url()}`)
      }
    })
    page.on('response', (res) => {
      if (new URL(res.url()).origin !== API_ORIGIN) return
      const call = `${res.request().method()} ${new URL(res.url()).pathname} ${res.status()}`
      apiCalls.push(call)
      if (res.status() < 200 || res.status() > 299) problems.push(`API call not 2xx: ${call}`)
    })

    const challenge = page.waitForResponse(
      (r) => r.url().startsWith(`${API_ORIGIN}/game/daily-challenge`) && r.request().method() === 'GET'
    )
    const colleges = page.waitForResponse((r) => r.url().startsWith(`${API_ORIGIN}/players/colleges`))
    await page.goto('/')

    const daily = await (await challenge).json()
    expectGameDate(daily.date, before)
    expect(daily.player?.name, 'daily-challenge returned a player').toBeTruthy()
    await colleges
    await expect(page.getByRole('heading', { name: daily.player.name })).toBeVisible()
    await expect(page.getByRole('combobox', { name: 'College guess' })).toBeEnabled()
    await page.waitForLoadState('networkidle')

    test.info().annotations.push({ type: 'API calls', description: apiCalls.join(', ') })
    expect(apiCalls.length).toBeGreaterThan(0)
    expect(problems).toEqual([])
  })
})

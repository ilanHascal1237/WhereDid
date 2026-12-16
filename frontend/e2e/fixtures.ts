import fs from 'node:fs'
import path from 'node:path'
import { test as base, expect, type Page, type Locator, type Response } from '@playwright/test'
import { API_URL, FRONTEND_DIR, WEB_URL } from './env'

export { expect }
export { API_URL, WEB_URL }

// ---------------------------------------------------------------------------
// Fixture data (the same file backend/scripts/seed_e2e.py loads)
// ---------------------------------------------------------------------------

interface SeedPlayer {
  id: string
  name: string
  league: 'NBA' | 'NFL'
  college: string
  tier: string
}
interface SeedCollege {
  espnId: string
  mascot: string
  conference: string
  colors: string
  aliases: string[]
}
interface Seed {
  dailyPlayerId: string
  colleges: Record<string, SeedCollege>
  players: SeedPlayer[]
}

export const seed: Seed = JSON.parse(
  fs.readFileSync(path.join(FRONTEND_DIR, 'e2e', 'fixtures', 'seed.json'), 'utf-8')
)
export const dailyPlayer = seed.players.find((p) => p.id === seed.dailyPlayerId)!
export const dailyCollege = seed.colleges[dailyPlayer.college]
export const collegeNames = Object.keys(seed.colleges)
export const collegeOfPlayer = (name: string) => {
  const p = seed.players.find((x) => x.name === name)
  if (!p) throw new Error(`Player ${name} is not in the fixture`)
  return p.college
}
export const collegeOfMascot = (mascot: string) => {
  const entry = Object.entries(seed.colleges).find(([, c]) => c.mascot === mascot)
  if (!entry) throw new Error(`Mascot ${mascot} is not in the fixture`)
  return entry[0]
}
/** Colleges that are not the given one, in fixture order. */
export const wrongColleges = (answer: string) => collegeNames.filter((c) => c !== answer)

// ---------------------------------------------------------------------------
// Guards: no external network, no console errors, no page errors
// ---------------------------------------------------------------------------

const ALLOWED_ORIGINS = new Set([new URL(WEB_URL).origin, new URL(API_URL).origin])
// index.html loads Google Fonts. Answered locally with an empty stylesheet so
// the tests never depend on the network; the system font fallback is used.
const STUBBED_HOSTS = new Set(['fonts.googleapis.com', 'fonts.gstatic.com'])
const CORS = { 'Access-Control-Allow-Origin': WEB_URL }

export interface AnalyticsEvent {
  type: string
  [key: string]: unknown
}

export interface Guard {
  /** Console errors matching this are expected in the current test. */
  allowConsoleError(pattern: RegExp): void
  /** Browser analytics events posted to /events (answered locally). */
  events: AnalyticsEvent[]
}

export const test = base.extend<{ guard: Guard }>({
  guard: [
    async ({ context, page }, use) => {
      const allowed: RegExp[] = []
      const consoleErrors: string[] = []
      const pageErrors: string[] = []
      const unexpectedRequests: string[] = []
      const events: AnalyticsEvent[] = []

      await context.addInitScript(() => {
        // Skip the first-visit "How to play" dialog.
        try {
          if (!window.localStorage.getItem('wheredid:seenHelp')) {
            window.localStorage.setItem('wheredid:seenHelp', 'true')
          }
        } catch {
          // storage blocked: the dialog would show; tests would notice
        }
      })

      await context.route('**/*', async (route) => {
        const url = new URL(route.request().url())
        if (url.protocol === 'data:' || url.protocol === 'blob:') return route.continue()
        if (STUBBED_HOSTS.has(url.hostname)) {
          return route.fulfill({ status: 200, contentType: 'text/css', body: '' })
        }
        if (url.origin === new URL(API_URL).origin && url.pathname === '/events') {
          // Fire-and-forget analytics. The API rate limits /events per IP
          // (30/min) and the whole suite shares one IP, so these are
          // recorded here instead of sent; tests can assert on them.
          try {
            events.push(JSON.parse(route.request().postData() || 'null'))
          } catch {
            events.push({ type: 'unparseable' })
          }
          return route.fulfill({ status: 204, headers: CORS })
        }
        if (ALLOWED_ORIGINS.has(url.origin)) return route.continue()
        unexpectedRequests.push(`${route.request().method()} ${url.href}`)
        return route.abort('blockedbyclient')
      })

      // The production build is minified, so console.error(err) prints just a
      // mangled class name; resolve the Error's own message from the args.
      const pending: Promise<void>[] = []
      page.on('console', (msg) => {
        if (msg.type() !== 'error') return
        pending.push(
          (async () => {
            const parts = [msg.text()]
            for (const arg of msg.args()) {
              const detail = await arg
                .evaluate((v) => (v instanceof Error ? `${v.name}: ${v.message}` : ''))
                .catch(() => '')
              if (detail) parts.push(detail)
            }
            const text = parts.join(' | ')
            if (!allowed.some((re) => re.test(text))) consoleErrors.push(text)
          })()
        )
      })
      page.on('pageerror', (err) => pageErrors.push(String(err)))

      await use({ allowConsoleError: (re) => allowed.push(re), events })

      await Promise.all(pending)
      expect(unexpectedRequests, 'requests outside the app and API').toEqual([])
      expect(pageErrors, 'uncaught page errors').toEqual([])
      expect(consoleErrors, 'console errors').toEqual([])
    },
    { auto: true },
  ],
})

// ---------------------------------------------------------------------------
// Page helpers
// ---------------------------------------------------------------------------

const isApi = (r: Response, pathPart: string) =>
  r.url().startsWith(API_URL) && new URL(r.url()).pathname.includes(pathPart)

export const guessInput = (page: Page) => page.getByRole('combobox', { name: 'College guess' })
export const modePicker = (page: Page) => page.getByRole('radiogroup', { name: 'Game mode' })
export const difficultyPicker = (page: Page) => page.getByRole('radiogroup', { name: 'Difficulty' })
export const resultTicket = (page: Page) => page.getByRole('article')

/**
 * Open Daily and wait until the board is ready for a guess, including the
 * college list that type-ahead filters (fetched once the input mounts).
 */
export async function openDaily(page: Page): Promise<{ playerId: string; date: string }> {
  const challenge = page.waitForResponse((r) => isApi(r, '/game/daily-challenge'))
  const colleges = page.waitForResponse((r) => isApi(r, '/players/colleges'))
  await page.goto('/')
  const body = await (await challenge).json()
  await colleges
  await expect(guessInput(page)).toBeEnabled()
  return { playerId: body.player.id, date: body.date }
}

/**
 * Select an option in a radio group and don't return until it is checked.
 *
 * Under heavy CPU load (two workers on a slow machine) a click can be
 * dispatched before a freshly mounted group has been painted, and the
 * browser drops it: the test then carried on with the old value (seen as
 * Endless sending difficulty=medium after clicking Hard). Click again in
 * that case instead of moving on. A click that never selects the option
 * still fails here, at the step that went wrong.
 */
export async function choose(group: Locator, name: string) {
  const radio = group.getByRole('radio', { name, exact: true })
  await expect(async () => {
    if ((await radio.getAttribute('aria-checked')) !== 'true') await radio.click()
    await expect(radio).toBeChecked({ timeout: 1_000 })
  }).toPass({ timeout: 10_000 })
}

export async function switchMode(page: Page, mode: 'Daily' | 'Endless' | 'Mascot') {
  await choose(modePicker(page), mode)
}

/** Type a guess and submit it with Enter; resolves once the API answered. */
export async function submitGuess(page: Page, text: string, endpoint = '/game/guess') {
  const input = guessInput(page)
  await input.fill(text)
  // Close the suggestion list so Enter submits exactly what was typed.
  await input.press('Escape')
  const answered = page.waitForResponse((r) => isApi(r, endpoint) && r.request().method() === 'POST')
  await input.press('Enter')
  const response = await answered
  expect(response.status()).toBe(200)
  return response
}

/** The h2 among `candidates` that is on screen (e.g. the current player). */
export async function visibleHeading(page: Page, candidates: string[]): Promise<string> {
  const heading = page.getByRole('heading', { level: 2 })
  let found = ''
  await expect
    .poll(async () => {
      const texts = await heading.allInnerTexts()
      found = texts.map((t) => t.trim()).find((t) => candidates.includes(t)) ?? ''
      return found
    })
    .not.toBe('')
  return found
}

/** Read what "Copy result" put on the clipboard (or the fallback box). */
export async function copiedResult(page: Page, ticket: Locator): Promise<string> {
  await ticket.getByRole('button', { name: 'Copy result' }).click()
  const status = ticket.getByRole('status')
  await expect(status).not.toHaveText('')
  if ((await status.innerText()).startsWith('Copied')) {
    return page.evaluate(() => navigator.clipboard.readText())
  }
  return ticket.getByRole('textbox', { name: 'Result text to copy' }).inputValue()
}

/** Read the Daily game saved in localStorage for `date`. */
export async function savedDaily(page: Page, date: string) {
  return page.evaluate((key) => JSON.parse(window.localStorage.getItem(key) || 'null'), `wheredid:daily:${date}`)
}

/**
 * `fetch` from inside the page, i.e. with the browser's origin and CORS.
 * With `json`, it POSTs that body as JSON.
 */
export async function browserFetch(
  page: Page,
  url: string,
  json?: Record<string, unknown>
): Promise<{ status: number; body: unknown }> {
  return page.evaluate(async ([u, j]) => {
    const res = await fetch(
      u as string,
      j
        ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(j) }
        : undefined
    )
    let body: unknown = null
    try {
      body = await res.json()
    } catch {
      // empty body
    }
    return { status: res.status, body }
  }, [url, json] as const)
}

import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { test, expect, type APIRequestContext, type Page } from '@playwright/test'
import { SHOTS_API_URL } from '../playwright.screenshots.config'

/**
 * README screenshots (npm run screenshots). Each test saves one PNG into
 * images/ at the repo root. Real data: the API syncs from ESPN on start, so
 * the daily player is whoever today's pick is.
 *
 * Browser state is seeded so the shots look lived-in: a six-day streak going
 * into today, and nine wins out of ten earlier dailies.
 */

const here = path.dirname(fileURLToPath(import.meta.url))
const IMAGES = path.resolve(here, '..', '..', 'images')
const shot = (name: string) => path.join(IMAGES, name)

// Wrong guesses to show, picked from big programs; whichever is the answer is skipped.
const DECOYS = ['Kansas', 'Duke', 'Kentucky', 'Alabama', 'Michigan']

const guessInput = (page: Page) => page.getByRole('combobox', { name: 'College guess' })

interface Daily {
  date: string
  playerName: string
  college: string
}

let daily: Daily

/** Wait for the ESPN sync, then learn today's answer by losing a throwaway round over the API. */
async function learnDaily(request: APIRequestContext): Promise<Daily> {
  await expect(async () => {
    const ready = await request.get(`${SHOTS_API_URL}/ready`)
    expect(ready.status()).toBe(200)
  }).toPass({ timeout: 330_000, intervals: [2_000] })

  const start = await (await request.get(`${SHOTS_API_URL}/game/daily-challenge?difficulty=hard`)).json()
  let token: string = start.roundToken
  let body: { player?: { college?: string }; roundToken?: string; outcome?: string } = {}
  for (let i = 0; i < start.maxGuesses; i++) {
    const res = await request.post(`${SHOTS_API_URL}/game/guess`, {
      data: { player_id: start.player.id, guessed_college: 'Not A Real School', difficulty: 'hard', round_token: token },
    })
    body = await res.json()
    token = body.roundToken!
  }
  expect(body.outcome).toBe('lost')
  return { date: start.date, playerName: start.player.name, college: body.player!.college! }
}

const isoDay = (date: string, offset: number) => {
  const [y, m, d] = date.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d + offset)).toISOString().slice(0, 10)
}

/** localStorage for a returning player: wins on the last six days, a loss before that, wins before that. */
function seedState(date: string, theme: 'light' | 'dark') {
  const results: Record<string, unknown> = {}
  for (let back = 1; back <= 10; back++) {
    const won = back !== 7
    results[isoDay(date, -back)] = {
      won,
      guesses: won ? 1 + (back % 3) : 4,
      maxGuesses: 4,
      difficulty: 'medium',
      hintsUsed: back % 3,
    }
  }
  return {
    'wheredid:dailyResults': results,
    'wheredid:streak': { count: 6, lastWonDate: isoDay(date, -1), best: 6 },
    'wheredid:difficulty': 'medium',
    'wheredid:theme': theme,
    // Returning player: don't open the "How to play" dialog over the game.
    'wheredid:seenHelp': true,
  }
}

async function openDaily(page: Page, theme: 'light' | 'dark' = 'light') {
  const state = seedState(daily.date, theme)
  await page.addInitScript((entries) => {
    // Only on the first load, so later reloads keep what the game saved.
    if (sessionStorage.getItem('shots-seeded')) return
    for (const [k, v] of Object.entries(entries)) localStorage.setItem(k, JSON.stringify(v))
    sessionStorage.setItem('shots-seeded', '1')
  }, state)
  await page.goto('/')
  await expect(guessInput(page)).toBeEnabled()
  await expect(page.getByRole('heading', { name: daily.playerName })).toBeVisible()
}

async function guess(page: Page, college: string, endpoint = '/game/guess') {
  const input = guessInput(page)
  await input.fill(college)
  await input.press('Escape')
  const answered = page.waitForResponse((r) => r.url().includes(endpoint) && r.request().method() === 'POST')
  await input.press('Enter')
  await answered
}

async function showHints(page: Page, count: number) {
  for (let i = 0; i < count; i++) {
    await page.getByRole('button', { name: /^Show (next )?hint/ }).click()
  }
}

/** Wait until every <img> on the page has loaded (headshots and logos come from ESPN). */
async function imagesLoaded(page: Page) {
  await expect
    .poll(() => page.evaluate(() => [...document.images].every((img) => img.complete)), { timeout: 15_000 })
    .toBe(true)
}

const wrong = () => DECOYS.filter((c) => c !== daily.college)

test.beforeAll(async ({ request }) => {
  // A first run waits for the ESPN sync (rosters plus depth charts), which
  // can take a few minutes; later runs against the same database skip it.
  test.setTimeout(360_000)
  daily = await learnDaily(request)
})

test('daily, in progress', async ({ page }) => {
  await openDaily(page)
  await showHints(page, 2)
  await guess(page, wrong()[0])
  await imagesLoaded(page)
  await page.screenshot({ path: shot('daily-mode.png'), fullPage: true })
})

test('daily, solved', async ({ page }) => {
  await openDaily(page)
  await showHints(page, 1)
  await guess(page, wrong()[0])
  await guess(page, wrong()[1])
  await guess(page, daily.college)
  await expect(page.getByRole('article')).toBeVisible()
  await imagesLoaded(page)
  await page.screenshot({ path: shot('daily-mode-won.png'), fullPage: true })
})

test('daily, dark theme', async ({ page }) => {
  await openDaily(page, 'dark')
  await showHints(page, 1)
  await guess(page, wrong()[0])
  await guess(page, daily.college)
  await expect(page.getByRole('article')).toBeVisible()
  await imagesLoaded(page)
  await page.screenshot({ path: shot('daily-mode-dark.png'), fullPage: true })
})

test('stats', async ({ page }) => {
  await openDaily(page)
  await guess(page, daily.college)
  await expect(page.getByRole('article')).toBeVisible()
  await page.getByRole('button', { name: 'Stats' }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.screenshot({ path: shot('stats.png') })
})

test('endless', async ({ page }) => {
  await openDaily(page)
  await page.getByRole('radiogroup', { name: 'Game mode' }).getByRole('radio', { name: 'Endless' }).click()
  const round = page.waitForResponse((r) => r.url().includes('/game/endless/next'))
  await page.getByRole('button', { name: 'Start' }).click()
  await round
  await expect(guessInput(page)).toBeEnabled()
  await imagesLoaded(page)
  await page.screenshot({ path: shot('endless-mode.png'), fullPage: true })
})

test('mascot', async ({ page }) => {
  await openDaily(page)
  await page.getByRole('radiogroup', { name: 'Game mode' }).getByRole('radio', { name: 'Mascot' }).click()
  const round = page.waitForResponse((r) => r.url().includes('/game/mascot/next'))
  await page.getByRole('button', { name: 'Start' }).click()
  await round
  await expect(guessInput(page)).toBeEnabled()
  await imagesLoaded(page)
  await page.screenshot({ path: shot('mascot-mode.png'), fullPage: true })
})

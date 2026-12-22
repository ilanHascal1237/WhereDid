import type { APIRequestContext, Page } from '@playwright/test'
import { test, expect, API_URL, dailyPlayer, openDaily, resultTicket, submitGuess, wrongColleges } from './fixtures'

// The "1,204 players today · 62% solved" line on the Daily screen and the
// result ticket, from GET /game/daily-stats. The count comes from the real
// analytics pipeline: the browser posts daily_start/daily_finish to /events,
// the API's writer batches them into Mongo every couple of seconds, and the
// stats endpoint counts distinct anonymous ids. The e2e API runs with
// TEST_DAILY_STATS_CACHE_SECONDS=0 (e2e/env.ts) instead of the 60 s cache, so
// a new finish shows up as soon as it's written, and DAILY_STATS_MIN_PLAYERS=1
// instead of the usual 10, so two players are enough to show the rate. The
// solve rate is only shown once the player has finished; while playing the
// line is just the count.
//
// The desktop and mobile projects run this at the same time against one
// database, so the other run's players can be in the count too: the
// assertions are "at least", never exact.
//
// Each run posts 4 real events per project. POST /events allows a burst of 20
// per IP and then 30 a minute (backend/app/routes/events.py), so
// --repeat-each above 2, or reruns within a minute against a reused API
// (E2E_REUSE_SERVERS), get 429s and fail here.

const LINE = /^([\d,]+) players? today · (\d{1,3})% solved$/
const COUNT_ONLY = /^([\d,]+) players? today$/
const MAX_GUESSES = 4 // the Daily's, for everyone

const headerLine = (page: Page) => page.locator('.community-stats')
const ticketLine = (page: Page) => resultTicket(page).getByText(LINE)

function countIn(text: string): number {
  const match = LINE.exec(text.trim())
  if (!match) throw new Error(`Not a players-today line: ${JSON.stringify(text)}`)
  return Number(match[1].replace(/,/g, ''))
}

/** Wait until the API counts at least `min` players today; returns its count. */
async function apiPlayersAtLeast(request: APIRequestContext, min: number): Promise<number> {
  let players = 0
  await expect
    .poll(
      async () => {
        const res = await request.get(`${API_URL}/game/daily-stats`)
        expect(res.status()).toBe(200)
        players = (await res.json()).players
        return players
      },
      { message: `players today reaches ${min}`, timeout: 15_000 }
    )
    .toBeGreaterThanOrEqual(min)
  return players
}

/** Reload, so the page fetches the stats again, and read the Daily screen's line. */
async function reloadAndReadLine(page: Page): Promise<number> {
  const stats = page.waitForResponse((r) => r.url().startsWith(`${API_URL}/game/daily-stats`) && r.ok())
  await page.reload()
  await stats
  await expect(headerLine(page)).toHaveText(LINE)
  return countIn(await headerLine(page).innerText())
}

/** Forget this browser's anonymous id and saved games: the next load is a new player. */
async function becomeNewPlayer(page: Page) {
  const before = await page.evaluate(() => window.localStorage.getItem('wheredid:cid'))
  await page.evaluate(() => {
    window.localStorage.clear()
    window.localStorage.setItem('wheredid:seenHelp', 'true')
  })
  return before
}

test.describe('Players today', () => {
  test('the line appears on the Daily screen and goes up after a new player finishes', async ({
    page,
    request,
  }) => {
    // The guard answers /events locally so the suite doesn't trip the API's
    // per-IP event limit; this test needs them to reach the API. A page route
    // wins over the guard's context route.
    await page.route(`${API_URL}/events`, (route) => route.continue())

    // First player: win. Once their events are written, the line shows on
    // the Daily screen and on the result ticket.
    await openDaily(page)
    await submitGuess(page, dailyPlayer.college)
    await expect(resultTicket(page)).toBeVisible()
    const afterFirst = await apiPlayersAtLeast(request, 1)
    const shownFirst = await reloadAndReadLine(page)
    expect(shownFirst).toBeGreaterThanOrEqual(afterFirst)
    await expect(ticketLine(page)).toBeVisible()
    expect(countIn(await ticketLine(page).innerText())).toBe(shownFirst)

    // Second player in the same browser, with a new anonymous id: a fresh
    // board. They lose, so the count goes up without depending on a win.
    const firstId = await becomeNewPlayer(page)
    await openDaily(page)
    expect(await page.evaluate(() => window.localStorage.getItem('wheredid:cid'))).not.toBe(firstId)
    // Not played yet: the count shows, the solve rate doesn't.
    await expect(headerLine(page)).toHaveText(COUNT_ONLY)
    for (const college of wrongColleges(dailyPlayer.college).slice(0, MAX_GUESSES)) {
      await submitGuess(page, college)
    }
    await expect(resultTicket(page)).toBeVisible()

    const afterSecond = await apiPlayersAtLeast(request, shownFirst + 1)
    const shownSecond = await reloadAndReadLine(page)
    expect(shownSecond).toBeGreaterThanOrEqual(afterSecond)
    expect(shownSecond).toBeGreaterThan(shownFirst)
    expect(countIn(await ticketLine(page).innerText())).toBe(shownSecond)
  })
})

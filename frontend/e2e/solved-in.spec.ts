import { randomUUID } from 'node:crypto'
import type { APIRequestContext, Page } from '@playwright/test'
import { test, expect, API_URL, dailyPlayer, openDaily, resultTicket, submitGuess, wrongColleges } from './fixtures'
import { DAILY_DIFFICULTY } from '../src/services/daily'

// "How everyone did today" on the Daily result ticket: the solved-in-X
// distribution from GET /game/daily-stats. The counts come from daily_result
// events that the API writes itself when a round ends in POST /game/guess, so
// unlike the players-today line this needs no /events from the browser. The
// e2e API runs with no stats cache (e2e/env.ts). The bars show from the second
// finisher, so each test has another player solve the day first. Every Daily player is compared
// with every other, so this doesn't depend on the board's difficulty.
//
// Other specs, and the other browser project, play the Daily against the same
// database at the same time, so the counts here are never exact: the test
// only checks what holds whatever else is in the day.

const MAX_GUESSES = 4 // the Daily's guesses

const everyone = (page: Page) => resultTicket(page).getByRole('region', { name: 'How everyone did today' })

/** Wait until the API has at least `min` Daily results today. */
async function finishedAtLeast(request: APIRequestContext, min: number) {
  await expect
    .poll(
      async () => {
        const res = await request.get(`${API_URL}/game/daily-stats`)
        expect(res.status()).toBe(200)
        return (await res.json()).results?.finished ?? 0
      },
      { message: `Daily results today reach ${min}`, timeout: 15_000 }
    )
    .toBeGreaterThanOrEqual(min)
}

/** Another player solves today's Daily, so this one isn't the only result. */
async function someoneElseSolves(request: APIRequestContext) {
  const daily = await (await request.get(`${API_URL}/game/daily-challenge`)).json()
  const res = await request.post(`${API_URL}/game/guess`, {
    headers: { 'X-Client-ID': randomUUID() },
    data: {
      player_id: dailyPlayer.id,
      guessed_college: dailyPlayer.college,
      difficulty: DAILY_DIFFICULTY,
      round_token: daily.roundToken,
    },
  })
  expect((await res.json()).outcome).toBe('won')
}

/** Reload so the finished board fetches the stats again. */
async function reloadStats(page: Page) {
  const stats = page.waitForResponse((r) => r.url().startsWith(`${API_URL}/game/daily-stats`) && r.ok())
  await page.reload()
  await stats
}

test.describe('How everyone did today', () => {
  test('a first-guess win marks your bar under a headline', async ({ page, request }) => {
    await someoneElseSolves(request)
    await openDaily(page)
    await submitGuess(page, dailyPlayer.college)
    await expect(resultTicket(page)).toBeVisible()
    await finishedAtLeast(request, 2)
    await reloadStats(page)

    const block = everyone(page)
    await expect(block).toBeVisible()
    await expect(
      block.getByRole('heading', { name: /^(You beat \d{1,2}% of players|Everyone solved it today)$/ })
    ).toBeVisible()
    // One row per guess count plus Missed; only the first is this player's.
    await expect(block.getByRole('listitem')).toHaveCount(MAX_GUESSES + 1)
    await expect(block.getByText(/^1 guess: \d{1,3}% of players, including you$/)).toBeAttached()
    await expect(block.getByText(/including you/)).toHaveCount(1)
  })

  test('a loss marks Missed and says how others did', async ({ page, request }) => {
    await someoneElseSolves(request)
    await openDaily(page)
    for (const college of wrongColleges(dailyPlayer.college).slice(0, MAX_GUESSES)) {
      await submitGuess(page, college)
    }
    await expect(resultTicket(page)).toBeVisible()
    await finishedAtLeast(request, 2)
    await reloadStats(page)

    const block = everyone(page)
    await expect(block.getByText(/^[\d,]+ of [\d,]+ players (missed|solved) it today$/)).toBeVisible()
    await expect(block.getByText(/^Missed: \d{1,3}% of players, including you$/)).toBeAttached()
    await expect(block.getByText(/including you/)).toHaveCount(1)
  })
})

import type { Page } from '@playwright/test'
import { test, expect, API_URL, dailyPlayer, openDaily, resultTicket, submitGuess } from './fixtures'

// "Top X%" beside the streak and win rate in the Stats tab. When a Daily
// ends, the browser adds its stat buckets to daily_finish (never the exact
// numbers); GET /game/daily-stats sends back today's bucket counts, and the
// browser works out the percent.
//
// The real bucket counts depend on whoever else played today in this run
// (the desktop and mobile projects share one database), so the response's
// buckets are replaced with fixed counts here. The date stays the API's own,
// so the notes only show for the day this browser finished. That the API
// accepts and counts the buckets is covered by backend/tests/test_daily_buckets.py.

const BUCKETS = {
  reported: 20,
  // streak 1 is bucket 1: 8 of 20 at or above it, so Top 40%
  currentStreak: [12, 4, 2, 1, 1, 0, 0, 0],
  // best streak 1: 14 of 20, Top 70%, too low to show
  longestStreak: [6, 4, 4, 3, 2, 1, 0, 0],
  // 100% is bucket 5: 5 of 20, Top 25%
  winRate: [10, 5, 0, 0, 0, 5],
  played: [8, 6, 3, 2, 1, 0],
}

async function withBuckets(page: Page, buckets: unknown) {
  await page.route(`${API_URL}/game/daily-stats*`, async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    await route.fulfill({ response, json: { ...body, buckets } })
  })
}

const statCell = (page: Page, label: string) =>
  page
    .getByRole('dialog', { name: 'Your stats' })
    .locator('.stat-grid > div')
    .filter({ has: page.getByRole('term').filter({ hasText: new RegExp(`^${label}$`) }) })

test.describe('Stats vs today’s players', () => {
  test('the finish event carries buckets and the Stats tab shows Top X%', async ({ page, guard }) => {
    await withBuckets(page, BUCKETS)
    await openDaily(page)
    await submitGuess(page, dailyPlayer.college)
    await expect(resultTicket(page)).toBeVisible()

    // A first-day win: streak 1, best 1, 100% won, 1 played, as bucket indexes.
    await expect
      .poll(() => guard.events.find((e) => e.type === 'daily_finish'))
      .toMatchObject({ streakBucket: 1, longestStreakBucket: 1, winRateBucket: 5, playedBucket: 0 })

    await page.getByRole('button', { name: 'Stats' }).click()
    const dialog = page.getByRole('dialog', { name: 'Your stats' })
    await expect(statCell(page, 'Won').getByRole('definition').first()).toHaveText('100%')
    await expect(statCell(page, 'Won').getByRole('definition').nth(1)).toHaveText("Top 25% of today's players")
    await expect(statCell(page, 'Streak').getByRole('definition').nth(1)).toHaveText("Top 40% of today's players")
    await expect(statCell(page, 'Best streak').getByRole('definition')).toHaveCount(1)
    await expect(statCell(page, 'Played').getByRole('definition')).toHaveCount(1)
    await expect(dialog.getByText('streaks and win rates their browsers report', { exact: false })).toBeVisible()
  })

  test('no notes when the server has too few reports', async ({ page }) => {
    await withBuckets(page, null)
    await openDaily(page)
    await submitGuess(page, dailyPlayer.college)
    await expect(resultTicket(page)).toBeVisible()

    // The Stats tab's own request: a response could be the one the finished
    // board asked for just before. Then let every withBuckets handler finish,
    // since one still running when the test ends fails it.
    const stats = page.waitForRequest((r) => r.url().startsWith(`${API_URL}/game/daily-stats`))
    await page.getByRole('button', { name: 'Stats' }).click()
    await (await stats).response()
    await page.unrouteAll({ behavior: 'wait' })
    await expect(statCell(page, 'Won').getByRole('definition')).toHaveText(['100%'])
    await expect(page.getByText(/Top \d+%/)).toHaveCount(0)
  })
})

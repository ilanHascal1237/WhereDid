import type { APIRequestContext, Locator, Page } from '@playwright/test'
import {
  test,
  expect,
  API_URL,
  copiedResult,
  dailyCollege,
  dailyPlayer,
  guessInput,
  openDaily,
  resultTicket,
  savedDaily,
  submitGuess,
  wrongColleges,
} from './fixtures'
// The storage keys and shapes come from the app itself, so a change to the
// format shows up here as a type error or a failing test, not a silent pass.
import { STREAK_KEY, dailyKey, formatShortDate, type Streak } from '../src/services/stats'
import { DAILY_RESULTS_KEY, type DailyResult } from '../src/services/storage'
import type { GameState } from '../src/types'

/**
 * Daily streaks live only in each player's localStorage. These tests seed
 * earlier days in the app's real storage format, then check the streak
 * everywhere it shows: the status bar above the board, the result ticket,
 * the share text and the stats dialog.
 */

// The Daily gives everyone 4 guesses. HINTS is what an old save held.
const MAX_GUESSES = 4
const HINTS = [`College Colors: ${dailyCollege.colors}`, `Conference: ${dailyCollege.conference}`]
const WRONG = wrongColleges(dailyPlayer.college)

// ---------------------------------------------------------------------------
// Dates
// ---------------------------------------------------------------------------

/** "2026-12-16" shifted by whole calendar days, with no time zone involved. */
function shiftDate(date: string, days: number): string {
  const [y, m, d] = date.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10)
}

/**
 * The server's Daily date (in GAME_TZ) and the instant it rolls over. Every
 * seeded day is relative to this, so a run near midnight still lines up with
 * what the API serves (the seed has Dailies for yesterday, today, tomorrow).
 */
async function serverDay(request: APIRequestContext): Promise<{ today: string; nextResetAt: string }> {
  const res = await request.get(`${API_URL}/game/daily-challenge`)
  expect(res.status()).toBe(200)
  const body = await res.json()
  return { today: body.date, nextResetAt: body.nextResetAt }
}

// ---------------------------------------------------------------------------
// Seeding localStorage in the app's format
// ---------------------------------------------------------------------------

const SEEDED_MARKER = 'e2e:seeded'

/**
 * Write these localStorage entries before the app's first load. Init scripts
 * run again on every reload, so a marker makes it a one-time seed: a reload
 * must see what the app saved, not the seed again.
 */
async function seedStorage(page: Page, entries: Record<string, unknown>) {
  await page.addInitScript(
    ([marker, data]) => {
      if (window.localStorage.getItem(marker)) return
      for (const [key, value] of Object.entries(data)) {
        window.localStorage.setItem(key, JSON.stringify(value))
      }
      window.localStorage.setItem(marker, '1')
    },
    [SEEDED_MARKER, entries] as const
  )
}

/** What recordDailyResult() stores for a finished day. */
const result = (won: boolean, guesses: number): DailyResult => ({
  won,
  guesses,
  maxGuesses: MAX_GUESSES,
  difficulty: 'medium',
  hintsUsed: 0,
})

/** Storage for a run of won days ending on `lastWon` (oldest first), as the app records them. */
function wonDays(lastWon: string, days: number, best = days): Record<string, unknown> {
  const results: Record<string, DailyResult> = {}
  for (let i = days - 1; i >= 0; i--) results[shiftDate(lastWon, -i)] = result(true, 2)
  const streak: Streak = { count: days, lastWonDate: lastWon, best }
  return { [DAILY_RESULTS_KEY]: results, [STREAK_KEY]: streak }
}

/**
 * A finished Daily as an old build saved it: before `date`, `guessOutcomes`,
 * `hintsRevealed` and `roundToken` existed (see services/daily.ts). Only the
 * fields GameState had back then.
 */
function oldFormatWin(guesses: string[]): Omit<GameState, 'date'> & { difficulty: string } {
  return {
    currentPlayer: {
      id: dailyPlayer.id,
      name: dailyPlayer.name,
      league: dailyPlayer.league,
      college: dailyPlayer.college,
    },
    difficulty: 'medium',
    guesses,
    maxGuesses: MAX_GUESSES,
    gameStatus: 'won',
    hints: HINTS,
  }
}

// ---------------------------------------------------------------------------
// Reading the streak back
// ---------------------------------------------------------------------------

/** The streak badge above the board (only rendered while the streak is live). */
const streakBadge = (page: Page) => page.getByLabel(/^\d+ day streak$/)

/** The value next to a <dt> label in a stats list (ticket or dialog). */
const statValue = (container: Locator, label: string) =>
  container
    .getByRole('term')
    .filter({ hasText: new RegExp(`^${label}$`) })
    .locator('xpath=following-sibling::dd[1]')

/** Open the stats dialog, check its Daily numbers, close it. */
async function expectStatsDialog(
  page: Page,
  expected: { played?: string; streak: string; best: string }
) {
  await page.getByRole('button', { name: 'Stats' }).click()
  const dialog = page.getByRole('dialog', { name: 'Your stats' })
  await expect(dialog).toBeVisible()
  if (expected.played) await expect(statValue(dialog, 'Played')).toHaveText(expected.played)
  await expect(statValue(dialog, 'Streak')).toHaveText(expected.streak)
  await expect(statValue(dialog, 'Best streak')).toHaveText(expected.best)
  await dialog.getByRole('button', { name: 'Close' }).click()
  await expect(dialog).toBeHidden()
}

const storedStreak = (page: Page) =>
  page.evaluate((key) => JSON.parse(window.localStorage.getItem(key) || 'null'), STREAK_KEY)

/** Go to the site in a page whose Daily is already finished (no guess box). */
async function openFinishedDaily(page: Page) {
  const challenge = page.waitForResponse(
    (r) => r.url().startsWith(`${API_URL}/game/daily-challenge`) && r.ok()
  )
  await page.goto('/')
  await challenge
  await expect(resultTicket(page)).toBeVisible()
}

// ---------------------------------------------------------------------------

test.describe('Daily streak persistence', () => {
  test("yesterday's win plus today's makes a 2-day streak on the ticket, in stats and in the share text", async ({
    page,
    request,
  }) => {
    const { today } = await serverDay(request)
    await seedStorage(page, wonDays(shiftDate(today, -1), 1))

    await openDaily(page)
    // Yesterday's win is still live before today is played.
    await expect(streakBadge(page)).toHaveAccessibleName('1 day streak')

    await submitGuess(page, dailyPlayer.college)
    const ticket = resultTicket(page)
    await expect(ticket.getByText('Solved in 1', { exact: true })).toBeVisible()
    await expect(statValue(ticket, 'Streak')).toHaveText('2')
    await expect(statValue(ticket, 'Played')).toHaveText('2')
    await expect(statValue(ticket, 'Won')).toHaveText('100%')
    await expect(streakBadge(page)).toHaveAccessibleName('2 day streak')

    const share = await copiedResult(page, ticket)
    expect(share.split('\n')).toContain('🔥 2 day streak')

    await expectStatsDialog(page, { played: '2', streak: '2', best: '2' })
    expect(await storedStreak(page)).toEqual({ count: 2, lastWonDate: today, best: 2 })
  })

  test('the streak and the finished ticket survive a reload and a new tab', async ({ page, context, request }) => {
    const { today } = await serverDay(request)
    await seedStorage(page, wonDays(shiftDate(today, -1), 1))
    await openDaily(page)
    await submitGuess(page, WRONG[0])
    await submitGuess(page, dailyPlayer.college)
    await expect(statValue(resultTicket(page), 'Streak')).toHaveText('2')

    const expectFinished = async (p: Page) => {
      const ticket = resultTicket(p)
      await expect(ticket.getByText('Solved in 2', { exact: true })).toBeVisible()
      await expect(ticket.getByRole('heading', { name: dailyPlayer.college })).toBeVisible()
      await expect(statValue(ticket, 'Streak')).toHaveText('2')
      await expect(statValue(ticket, 'Played')).toHaveText('2')
      await expect(streakBadge(p)).toHaveAccessibleName('2 day streak')
      await expect(guessInput(p)).toHaveCount(0)
    }

    const challenge = page.waitForResponse((r) => r.url().startsWith(`${API_URL}/game/daily-challenge`))
    await page.reload()
    await challenge
    await expectFinished(page)

    // A second tab shares the same localStorage.
    const tab = await context.newPage()
    await openFinishedDaily(tab)
    await expectFinished(tab)
    const share = await copiedResult(tab, resultTicket(tab))
    expect(share.split('\n')).toContain('🔥 2 day streak')
    await expectStatsDialog(tab, { played: '2', streak: '2', best: '2' })
    await tab.close()
  })

  test('a missed day resets the streak to 0 but keeps the best streak', async ({ page, request }) => {
    const { today } = await serverDay(request)
    // Won 3 days in a row ending the day before yesterday (best ever: 5),
    // then didn't play yesterday.
    const lastWon = shiftDate(today, -2)
    await seedStorage(page, wonDays(lastWon, 3, 5))

    await openDaily(page)
    await expect(page.getByText(formatShortDate(today), { exact: false }).first()).toBeVisible()
    await expect(streakBadge(page)).toHaveCount(0)
    await expectStatsDialog(page, { played: '3', streak: '0', best: '5' })

    // Today's win starts a new streak at 1; the best stays.
    await submitGuess(page, dailyPlayer.college)
    const ticket = resultTicket(page)
    await expect(statValue(ticket, 'Streak')).toHaveText('1')
    await expect(streakBadge(page)).toHaveAccessibleName('1 day streak')
    expect((await copiedResult(page, ticket)).split('\n')).toContain('🔥 1 day streak')
    await expectStatsDialog(page, { played: '4', streak: '1', best: '5' })
    expect(await storedStreak(page)).toEqual({ count: 1, lastWonDate: today, best: 5 })
  })

  for (const mode of ['Endless', 'Mascot'] as const) {
    test(`a missed day reads 0 in stats opened from ${mode}, without Daily loading that day`, async ({
      page,
      request,
    }) => {
      const { today } = await serverDay(request)
      // Same history as above: won through the day before yesterday (best
      // ever 5). The player comes back straight into another mode, so no
      // Daily board for today (or yesterday) is in storage.
      await seedStorage(page, { ...wonDays(shiftDate(today, -2), 3, 5), 'wheredid:mode': mode.toLowerCase() })
      const asked = page.waitForResponse((r) => r.url() === `${API_URL}/ready`)
      let dailyRequests = 0
      page.on('request', (r) => {
        if (r.url().startsWith(`${API_URL}/game/daily-challenge`)) dailyRequests++
      })

      await page.goto('/')
      await expect(page.getByRole('radio', { name: mode, exact: true })).toBeChecked()
      await expectStatsDialog(page, { played: '3', streak: '0', best: '5' })
      expect((await (await asked).json()).gameDate).toBe(today)

      // Asked once for the day: reopening doesn't ask again.
      let readyAgain = 0
      page.on('request', (r) => {
        if (r.url() === `${API_URL}/ready`) readyAgain++
      })
      await expectStatsDialog(page, { played: '3', streak: '0', best: '5' })
      expect(readyAgain).toBe(0)
      expect(dailyRequests).toBe(0)
      // Storage keeps the old count until the next win starts a new streak.
      expect(await storedStreak(page)).toEqual({ count: 3, lastWonDate: shiftDate(today, -2), best: 5 })
    })
  }

  test(`yesterday's win is still live in stats opened from Endless`, async ({ page, request }) => {
    const { today } = await serverDay(request)
    await seedStorage(page, { ...wonDays(shiftDate(today, -1), 2), 'wheredid:mode': 'endless' })
    await page.goto('/')
    await expect(page.getByRole('radio', { name: 'Endless', exact: true })).toBeChecked()
    await expectStatsDialog(page, { played: '2', streak: '2', best: '2' })
  })

  test('a loss today ends the streak', async ({ page, request }) => {
    const { today } = await serverDay(request)
    await seedStorage(page, wonDays(shiftDate(today, -1), 4))

    await openDaily(page)
    await expect(streakBadge(page)).toHaveAccessibleName('4 day streak')

    for (const wrong of WRONG.slice(0, MAX_GUESSES)) await submitGuess(page, wrong)
    const ticket = resultTicket(page)
    await expect(ticket.getByText('Out of guesses', { exact: true })).toBeVisible()
    await expect(statValue(ticket, 'Streak')).toHaveText('0')
    await expect(streakBadge(page)).toHaveCount(0)
    const share = await copiedResult(page, ticket)
    expect(share).toContain('X/4')
    expect(share).not.toContain('🔥')
    await expectStatsDialog(page, { played: '5', streak: '0', best: '4' })

    // Still over after a reload. Storage keeps the old count (and best)
    // until the next win starts a new streak.
    const challenge = page.waitForResponse((r) => r.url().startsWith(`${API_URL}/game/daily-challenge`))
    await page.reload()
    await challenge
    await expect(statValue(resultTicket(page), 'Streak')).toHaveText('0')
    await expect(streakBadge(page)).toHaveCount(0)
    expect(await storedStreak(page)).toEqual({ count: 4, lastWonDate: shiftDate(today, -1), best: 4 })
  })

  test('after the midnight Eastern rollover the next day plays with its own round token and extends the streak', async ({
    page,
    request,
  }) => {
    // page.clock moves the browser's clock, and the X-Test-Game-Date header
    // (ALLOW_TEST_GAME_DATE, test-only, see backend/app/testclock.py) moves
    // the API's game date for this page's requests only, so other tests
    // running against the same API still see the real day. The browser is set
    // a few minutes before the server's real next reset; when it passes it,
    // the API is told it's the next day too, as it would be at a real midnight.
    const { today, nextResetAt } = await serverDay(request)
    const reset = Date.parse(nextResetAt)
    const DAY_MS = 24 * 60 * 60 * 1000
    const tomorrow = shiftDate(today, 1)
    await seedStorage(page, wonDays(shiftDate(today, -1), 1))

    let gameDate: string | null = null
    await page.route(`${API_URL}/**`, (route) =>
      gameDate
        ? route.fallback({ headers: { ...route.request().headers(), 'x-test-game-date': gameDate } })
        : route.fallback()
    )
    const dailyResponse = () =>
      page.waitForResponse((r) => r.url().startsWith(`${API_URL}/game/daily-challenge`) && r.ok())

    // The clock keeps running from here, so leave room for the win first.
    await page.clock.install({ time: reset - 10 * 60_000 })
    const first = dailyResponse()
    await openDaily(page)
    const day1 = await (await first).json()
    expect(day1.date).toBe(today)
    await submitGuess(page, dailyPlayer.college)
    let ticket = resultTicket(page)
    await expect(statValue(ticket, 'Streak')).toHaveText('2')
    await expect(ticket.getByRole('timer')).toHaveAccessibleName(/^Next player in (9|10) minutes$/)

    // Midnight Eastern: the countdown runs out and the next day loads from
    // the API, with a round token for that day and the next reset a day on.
    gameDate = tomorrow
    const second = dailyResponse()
    await page.clock.fastForward('10:05')
    const day2 = await (await second).json()
    expect(day2.date).toBe(tomorrow)
    expect(Date.parse(day2.nextResetAt)).toBe(reset + DAY_MS)
    expect(day2.roundToken).not.toBe(day1.roundToken)
    await expect(guessInput(page)).toBeEnabled()
    await expect(page.getByText(`${MAX_GUESSES} guesses left`)).toBeVisible()
    await expect(page.getByText(formatShortDate(tomorrow), { exact: false }).first()).toBeVisible()
    // Won yesterday (from the new day's point of view): still live.
    await expect(streakBadge(page)).toHaveAccessibleName('2 day streak')

    // Play the new day: the API accepts its round token and the streak extends.
    const guessed = page.waitForResponse((r) => r.url() === `${API_URL}/game/guess`)
    await submitGuess(page, dailyPlayer.college)
    const guess = await guessed
    expect(guess.status()).toBe(200)
    expect((await guess.json()).outcome).toBe('won')
    ticket = resultTicket(page)
    await expect(ticket.getByText('Solved in 1', { exact: true })).toBeVisible()
    await expect(statValue(ticket, 'Streak')).toHaveText('3')
    await expect(streakBadge(page)).toHaveAccessibleName('3 day streak')
    expect((await copiedResult(page, ticket)).split('\n')).toContain('🔥 3 day streak')
    await expectStatsDialog(page, { played: '3', streak: '3', best: '3' })
    expect(await storedStreak(page)).toEqual({ count: 3, lastWonDate: tomorrow, best: 3 })

    // Skip a day: two days after that win the streak is gone, the best stays.
    gameDate = shiftDate(today, 3)
    await page.clock.setSystemTime(reset + 2 * DAY_MS + 12 * 60 * 60 * 1000)
    const third = dailyResponse()
    await openDaily(page)
    expect((await (await third).json()).date).toBe(gameDate)
    await expect(page.getByText(formatShortDate(gameDate), { exact: false }).first()).toBeVisible()
    await expect(streakBadge(page)).toHaveCount(0)
    await expectStatsDialog(page, { played: '3', streak: '0', best: '3' })
  })

  test('saved games in the old format still load and count', async ({ page, request }) => {
    const { today } = await serverDay(request)
    const yesterday = shiftDate(today, -1)
    // Old builds stored only the per-day game (no dailyResults) and a streak
    // without `best`.
    const oldStreak: Streak = { count: 2, lastWonDate: today }
    await seedStorage(page, {
      [dailyKey(yesterday)]: oldFormatWin([WRONG[0], dailyPlayer.college]),
      [dailyKey(today)]: oldFormatWin([WRONG[1], dailyPlayer.college]),
      [STREAK_KEY]: oldStreak,
    })

    await openFinishedDaily(page)
    const ticket = resultTicket(page)
    await expect(ticket.getByText('Solved in 2', { exact: true })).toBeVisible()
    await expect(ticket.getByRole('heading', { name: dailyPlayer.college })).toBeVisible()
    // No guessOutcomes: every guess but a final win counts as wrong.
    await expect(ticket.getByRole('img', { name: 'Your guesses: wrong, correct, unused, unused' })).toBeVisible()
    // No hintsRevealed: none shown.
    await expect(ticket.getByText('Hints used: 0/2')).toBeVisible()
    await expect(statValue(ticket, 'Streak')).toHaveText('2')
    await expect(statValue(ticket, 'Played')).toHaveText('2')
    await expect(statValue(ticket, 'Won')).toHaveText('100%')
    await expect(streakBadge(page)).toHaveAccessibleName('2 day streak')
    const share = await copiedResult(page, ticket)
    expect(share).toContain('🟥 🟩  2/4')
    expect(share.split('\n')).toContain('🔥 2 day streak')
    await expectStatsDialog(page, { played: '2', streak: '2', best: '2' })

    // The app re-saves today's game with the server's date filled in.
    await expect.poll(async () => (await savedDaily(page, today))?.date).toBe(today)
  })

  test('with localStorage blocked the game still plays and shows no streak', async ({ page }) => {
    // What Safari and some privacy settings do: touching localStorage throws.
    await page.addInitScript(() => {
      Object.defineProperty(window, 'localStorage', {
        configurable: true,
        get() {
          throw new DOMException('The operation is insecure.', 'SecurityError')
        },
      })
    })

    const challenge = page.waitForResponse((r) => r.url().startsWith(`${API_URL}/game/daily-challenge`))
    await page.goto('/')
    await challenge
    // It can't remember the help was seen, so the first-visit dialog shows.
    const help = page.getByRole('dialog', { name: 'How to play' })
    await expect(help).toBeVisible()
    await help.getByRole('button', { name: 'Close' }).click()
    await expect(help).toBeHidden()
    await expect(guessInput(page)).toBeEnabled()

    await submitGuess(page, WRONG[0])
    await submitGuess(page, dailyPlayer.college)
    const ticket = resultTicket(page)
    await expect(ticket.getByText('Solved in 2', { exact: true })).toBeVisible()
    await expect(statValue(ticket, 'Streak')).toHaveText('0')
    await expect(streakBadge(page)).toHaveCount(0)
    const share = await copiedResult(page, ticket)
    expect(share).toContain('🟥 🟩  2/4')
    expect(share).not.toContain('🔥')

    // Nothing could be saved, so the stats dialog has no Daily games.
    await page.getByRole('button', { name: 'Stats' }).click()
    const dialog = page.getByRole('dialog', { name: 'Your stats' })
    await expect(dialog.getByText('No Daily games yet.', { exact: false })).toBeVisible()
    await expect(statValue(dialog, 'Streak')).toHaveCount(0)
    await dialog.getByRole('button', { name: 'Close' }).click()
    await expect(dialog).toBeHidden()
  })
})

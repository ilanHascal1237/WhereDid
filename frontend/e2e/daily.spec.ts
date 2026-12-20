import {
  test,
  expect,
  API_URL,
  choose,
  browserFetch,
  copiedResult,
  dailyCollege,
  dailyPlayer,
  difficultyPicker,
  guessInput,
  openDaily,
  resultTicket,
  savedDaily,
  submitGuess,
  wrongColleges,
} from './fixtures'

// Daily defaults to Medium: 4 guesses, 2 hints (colors, then conference).
const MAX_GUESSES = 4
const HINTS = [`College Colors: ${dailyCollege.colors}`, `Conference: ${dailyCollege.conference}`]
const WRONG = wrongColleges(dailyPlayer.college)

test.describe('Daily', () => {
  test('win on the first guess with keyboard autocomplete', async ({ page, guard }) => {
    await openDaily(page)
    await expect(page.getByRole('heading', { name: dailyPlayer.name })).toBeVisible()
    await expect(page.getByText(`${MAX_GUESSES} guesses left`)).toBeVisible()

    const input = guessInput(page)
    await input.click()
    await input.pressSequentially(dailyPlayer.college.slice(0, 4))
    const option = page.getByRole('option', { name: dailyPlayer.college })
    await expect(option).toBeVisible()
    await input.press('ArrowDown')
    await expect(option).toHaveAttribute('aria-selected', 'true')
    await expect(input).toHaveAttribute('aria-activedescendant', (await option.getAttribute('id'))!)

    const answered = page.waitForResponse((r) => r.url().includes('/game/guess'))
    await input.press('Enter')
    const result = await (await answered).json()
    expect(result).toMatchObject({ correct: true, outcome: 'won', guessesUsed: 1 })
    expect(JSON.parse((await answered).request().postData()!).guessed_college).toBe(dailyPlayer.college)

    const ticket = resultTicket(page)
    await expect(ticket).toBeVisible()
    await expect(ticket.getByText('Solved in 1', { exact: true })).toBeVisible()
    await expect(ticket.getByRole('heading', { name: dailyPlayer.college })).toBeVisible()
    await expect(ticket.getByRole('img', { name: /Your guesses: correct, unused/ })).toBeVisible()
    await expect(guessInput(page)).toHaveCount(0)

    // The browser reported the start and the finish of the day.
    expect(guard.events.map((e) => e.type)).toEqual(['daily_start', 'daily_finish'])
    expect(guard.events[1]).toMatchObject({ won: true, guesses: 1, difficulty: 'medium' })
  })

  test('suggestions show up when typing starts before the college list has loaded', async ({ page }) => {
    let releaseList: () => void = () => {}
    const listHeld = new Promise<void>((resolve) => (releaseList = resolve))
    await page.route(`${API_URL}/players/colleges`, async (route) => {
      await listHeld
      await route.continue()
    })
    const listRequested = page.waitForRequest(`${API_URL}/players/colleges`)
    await page.goto('/')
    await listRequested
    const input = guessInput(page)
    await input.click()
    await input.pressSequentially(dailyPlayer.college.slice(0, 4))
    await expect(page.getByRole('option')).toHaveCount(0)

    releaseList()
    await expect(page.getByRole('option', { name: dailyPlayer.college })).toBeVisible()
  })

  test('lose by running out of guesses', async ({ page }) => {
    await openDaily(page)
    for (let i = 0; i < MAX_GUESSES; i++) {
      await submitGuess(page, WRONG[i])
      if (i < MAX_GUESSES - 1) {
        const left = MAX_GUESSES - i - 1
        await expect(page.getByText(`${left} guess${left === 1 ? '' : 'es'} left`)).toBeVisible()
      }
    }
    const ticket = resultTicket(page)
    await expect(ticket.getByText('Out of guesses', { exact: true })).toBeVisible()
    await expect(ticket.getByRole('heading', { name: dailyPlayer.college })).toBeVisible()
    await expect(ticket.getByText(dailyPlayer.name)).toBeVisible()
    await expect(page.getByRole('region', { name: 'Previous guesses' }).getByRole('listitem')).toHaveCount(
      MAX_GUESSES
    )
  })

  test('a repeated guess is blocked without using a guess', async ({ page }) => {
    await openDaily(page)
    await submitGuess(page, WRONG[0])
    await expect(page.getByText(`${MAX_GUESSES - 1} guesses left`)).toBeVisible()

    let guessRequests = 0
    page.on('request', (r) => {
      if (r.url().includes('/game/guess')) guessRequests++
    })
    const input = guessInput(page)
    await input.fill(WRONG[0].toUpperCase())
    await input.press('Escape')
    await input.press('Enter')
    await expect(page.getByRole('status').filter({ hasText: 'You already guessed' })).toHaveText(
      `You already guessed ${WRONG[0].toUpperCase()}.`
    )
    await expect(page.getByText(`${MAX_GUESSES - 1} guesses left`)).toBeVisible()
    await expect(page.getByRole('region', { name: 'Previous guesses' }).getByRole('listitem')).toHaveCount(1)
    expect(guessRequests).toBe(0)
  })

  test('a guess that names no college is turned away without using a guess', async ({ page, guard }) => {
    guard.allowConsoleError(/422|Error submitting guess/)
    await openDaily(page)
    const input = guessInput(page)
    await input.fill('zzqx')
    await input.press('Escape')
    const answered = page.waitForResponse((r) => r.url().includes('/game/guess'))
    await input.press('Enter')
    expect((await answered).status()).toBe(422)
    await expect(page.getByText(/We don't know a college called 'zzqx'.*wasn't counted/)).toBeVisible()
    await expect(page.getByText(`${MAX_GUESSES} guesses left`)).toBeVisible()
    await expect(input).toHaveValue('zzqx')
    // The round carries on as if nothing happened.
    await submitGuess(page, WRONG[0])
    await expect(page.getByText(`${MAX_GUESSES - 1} guesses left`)).toBeVisible()
  })
})

test.describe('Daily hints', () => {
  test('hidden at first, revealed one at a time, kept on reload, shown on the ticket and share', async ({
    page,
  }) => {
    await openDaily(page)
    const hints = page.getByRole('region', { name: 'Hints' })
    await expect(hints.getByRole('listitem')).toHaveCount(0)
    await expect(hints.getByText('0/2 shown')).toBeVisible()
    for (const h of HINTS) await expect(page.getByText(h)).toHaveCount(0)

    await hints.getByRole('button', { name: 'Show hint, 2 available' }).click()
    await expect(hints.getByRole('listitem')).toHaveText([HINTS[0]].map((h) => new RegExp(h)))
    await hints.getByRole('button', { name: 'Show next hint, 1 available' }).click()
    await expect(hints.getByRole('listitem')).toHaveText(HINTS.map((h) => new RegExp(h)))
    await expect(hints.getByRole('button', { name: /hint, \d available/ })).toHaveCount(0)
    await expect(hints.getByText('2/2 shown')).toBeVisible()

    await page.reload()
    await expect(guessInput(page)).toBeEnabled()
    await expect(hints.getByRole('listitem')).toHaveText(HINTS.map((h) => new RegExp(h)))
    await expect(hints.getByRole('button', { name: /hint, \d available/ })).toHaveCount(0)

    await submitGuess(page, dailyPlayer.college)
    const ticket = resultTicket(page)
    await expect(ticket.getByText('Hints used: 2/2')).toBeVisible()
    const share = await copiedResult(page, ticket)
    expect(share).toContain('🟩  1/4 · 💡2')
    expect(share).not.toContain(dailyPlayer.college)
  })

  test('share text has no 💡 when no hints were used', async ({ page }) => {
    await openDaily(page)
    await submitGuess(page, WRONG[0])
    await submitGuess(page, dailyPlayer.college)
    const ticket = resultTicket(page)
    await expect(ticket.getByText('Hints used: 0/2')).toBeVisible()
    const share = await copiedResult(page, ticket)
    expect(share).toMatch(/^WhereDid · \w{3} \d{1,2} · Medium\n🟥 🟩 {2}2\/4\n🔥 1 day streak\nhttps?:\/\/\S+$/)
    // The last line links to the game, using the site's own address.
    expect(share.split('\n').pop()).toBe(new URL(page.url()).origin)
    expect(share).not.toContain('💡')
  })
})

test.describe('Daily persistence', () => {
  test('a reload mid-game resumes the same state', async ({ page }) => {
    const { date } = await openDaily(page)
    await page.getByRole('button', { name: 'Show hint, 2 available' }).click()
    await submitGuess(page, WRONG[0])
    await expect(page.getByText('Difficulty is locked once you\'ve guessed.')).toBeVisible()
    const before = await savedDaily(page, date)

    await page.reload()
    await expect(guessInput(page)).toBeEnabled()
    await expect(page.getByText(`${MAX_GUESSES - 1} guesses left`)).toBeVisible()
    await expect(page.getByRole('region', { name: 'Previous guesses' }).getByRole('listitem')).toHaveText([
      new RegExp(WRONG[0]),
    ])
    await expect(page.getByRole('region', { name: 'Hints' }).getByRole('listitem')).toHaveText([
      new RegExp(HINTS[0]),
    ])
    for (const radio of await difficultyPicker(page).getByRole('radio').all()) await expect(radio).toBeDisabled()

    // The saved round token still works after the reload.
    await submitGuess(page, dailyPlayer.college)
    await expect(resultTicket(page).getByText('Solved in 2', { exact: true })).toBeVisible()
    expect(before.roundToken).toBeTruthy()
  })

  test('after finishing, a reload shows the ticket, not a fresh board', async ({ page }) => {
    await openDaily(page)
    await submitGuess(page, dailyPlayer.college)
    await expect(resultTicket(page)).toBeVisible()

    const challenge = page.waitForResponse((r) => r.url().includes('/game/daily-challenge'))
    await page.reload()
    await challenge
    const ticket = resultTicket(page)
    await expect(ticket.getByText('Solved in 1', { exact: true })).toBeVisible()
    await expect(ticket.getByRole('heading', { name: dailyPlayer.college })).toBeVisible()
    await expect(guessInput(page)).toHaveCount(0)
  })

  test('the stats dialog shows played, win % and streak after a win', async ({ page }) => {
    await openDaily(page)
    await page.getByRole('button', { name: 'Stats' }).click()
    const dialog = page.getByRole('dialog', { name: 'Your stats' })
    await expect(dialog.getByText('No Daily games yet.', { exact: false })).toBeVisible()
    await dialog.getByRole('button', { name: 'Close' }).click()
    await expect(dialog).toBeHidden()

    await submitGuess(page, WRONG[0])
    await submitGuess(page, dailyPlayer.college)
    await expect(resultTicket(page)).toBeVisible()
    await expect(page.getByLabel('1 day streak')).toBeVisible()

    await page.getByRole('button', { name: 'Stats' }).click()
    await expect(dialog).toBeVisible()
    const stat = (label: string) => dialog.getByRole('term').filter({ hasText: new RegExp(`^${label}$`) }).locator('xpath=following-sibling::dd[1]')
    await expect(stat('Played')).toHaveText('1')
    await expect(stat('Won')).toHaveText('100%')
    await expect(stat('Streak')).toHaveText('1')
    await expect(stat('Best streak')).toHaveText('1')
    await expect(dialog.getByText('1 win in 2 guesses')).toBeAttached()
    await page.keyboard.press('Escape')
    await expect(dialog).toBeHidden()
  })
})

test.describe('Round tokens (browser side)', () => {
  test('the answer cannot be fetched before the round is over', async ({ page, guard }) => {
    // Chrome logs every 4xx response as a console error.
    guard.allowConsoleError(/Failed to load resource: the server responded with a status of 403/)
    const { playerId, date } = await openDaily(page)
    expect(playerId).toBe(dailyPlayer.id)

    const noToken = await browserFetch(page, `${API_URL}/game/reveal/${playerId}`)
    expect(noToken.status).toBe(403)
    expect(JSON.stringify(noToken.body)).not.toContain(dailyPlayer.college)

    await submitGuess(page, WRONG[0])
    const midGame = (await savedDaily(page, date)).roundToken as string
    const early = await browserFetch(
      page,
      `${API_URL}/game/reveal/${playerId}?round_token=${encodeURIComponent(midGame)}`
    )
    expect(early.status).toBe(403)

    for (const wrong of WRONG.slice(1, MAX_GUESSES)) await submitGuess(page, wrong)
    await expect(resultTicket(page).getByText('Out of guesses', { exact: true })).toBeVisible()
    const finalToken = (await savedDaily(page, date)).roundToken as string
    const after = await browserFetch(
      page,
      `${API_URL}/game/reveal/${playerId}?round_token=${encodeURIComponent(finalToken)}`
    )
    expect(after.status).toBe(200)
    expect(after.body).toMatchObject({ id: playerId, name: dailyPlayer.name, college: dailyPlayer.college })
  })

  test('a guess without a round token is rejected and reveals nothing', async ({ page, guard }) => {
    guard.allowConsoleError(/Failed to load resource: the server responded with a status of 403/)
    const { playerId } = await openDaily(page)
    const daily = await browserFetch(page, `${API_URL}/game/guess`, {
      player_id: playerId,
      guessed_college: dailyPlayer.college,
      difficulty: 'medium',
    })
    expect(daily.status).toBe(403)
    expect(JSON.stringify(daily.body)).not.toContain(dailyPlayer.college)

    const mascot = await browserFetch(page, `${API_URL}/game/mascot/guess`, {
      college_id: dailyCollege.espnId,
      guessed_college: dailyPlayer.college,
      difficulty: 'medium',
    })
    expect(mascot.status).toBe(403)
  })

  test('an unfinished save without a round token starts a fresh board', async ({ page }) => {
    // Saves from before round tokens existed. The old `used` resume is gone,
    // so the day starts over with a full set of guesses and a new token.
    const { date } = await openDaily(page)
    await submitGuess(page, WRONG[0])
    await page.evaluate((key) => {
      const saved = JSON.parse(window.localStorage.getItem(key)!)
      delete saved.roundToken
      window.localStorage.setItem(key, JSON.stringify(saved))
    }, `wheredid:daily:${date}`)

    const challengeUrls: string[] = []
    page.on('request', (r) => {
      if (r.url().includes('/game/daily-challenge')) challengeUrls.push(r.url())
    })
    await page.reload()
    await expect(page.getByText(`${MAX_GUESSES} guesses left`)).toBeVisible()
    await expect(page.getByRole('region', { name: 'Previous guesses' })).toHaveCount(0)
    expect(challengeUrls.length).toBeGreaterThan(0)
    for (const url of challengeUrls) expect(new URL(url).searchParams.has('used')).toBe(false)
    await expect.poll(async () => (await savedDaily(page, date)).roundToken).toBeTruthy()

    await submitGuess(page, WRONG[0])
    await expect(page.getByText(`${MAX_GUESSES - 1} guesses left`)).toBeVisible()
  })
})

test.describe('Daily difficulty', () => {
  test('changing difficulty while the first load is in flight keeps the new difficulty', async ({ page }) => {
    // First visit saves an untouched board, so the next load is the "quiet"
    // one that keeps the difficulty picker usable while it runs.
    await openDaily(page)

    let releaseMedium: () => void = () => {}
    const mediumHeld = new Promise<void>((resolve) => (releaseMedium = resolve))
    await page.route(`${API_URL}/game/daily-challenge?*`, async (route) => {
      if (new URL(route.request().url()).searchParams.get('difficulty') === 'medium') await mediumHeld
      await route.continue()
    })

    const mediumRequest = page.waitForRequest((r) => r.url().includes('difficulty=medium'))
    await page.reload()
    await mediumRequest
    await choose(difficultyPicker(page), 'Hard')
    await expect(page.getByText('3 guesses left')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Show hint, 1 available' })).toBeVisible()

    const mediumDone = page.waitForResponse((r) => r.url().includes('difficulty=medium'))
    releaseMedium()
    await mediumDone
    await page.waitForLoadState('networkidle')
    await expect(difficultyPicker(page).getByRole('radio', { name: 'Hard' })).toBeChecked()
    await expect(page.getByText('3 guesses left')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Show hint, 1 available' })).toBeVisible()
  })
})

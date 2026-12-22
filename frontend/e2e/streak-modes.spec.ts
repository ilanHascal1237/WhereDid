import {
  test,
  expect,
  API_URL,
  choose,
  collegeOfMascot,
  collegeOfPlayer,
  difficultyPicker,
  guessInput,
  seed,
  submitGuess,
  switchMode,
  visibleHeading,
  wrongColleges,
  type Guard,
} from './fixtures'
import type { Page } from '@playwright/test'

const playerNames = seed.players.map((p) => p.name)
const mascotPrompts = Object.values(seed.colleges).map((c) => `${c.mascot}?`)

const scoreboard = (page: Page) => page.locator('.scoreboard')
const lives = (page: Page, n: number) => page.getByRole('img', { name: `${n} of 3 lives left` })

async function startRun(page: Page) {
  await page.getByRole('button', { name: /^(Start|Play again)$/ }).click()
  await expect(guessInput(page)).toBeEnabled()
}

test.describe('Endless', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/')
    await switchMode(page, 'Endless')
  })

  test('a correct guess scores a point', async ({ page }) => {
    await startRun(page)
    await expect(lives(page, 3)).toBeVisible()
    const name = await visibleHeading(page, playerNames)
    const college = collegeOfPlayer(name)

    await submitGuess(page, college)
    await expect(page.getByRole('heading', { name: 'Correct!' })).toBeVisible()
    await expect(page.getByText(`${name} went to ${college}`)).toBeVisible()
    await expect(scoreboard(page)).toContainText('Score 1')
    await expect(lives(page, 3)).toBeVisible()

    // Next round: a different player, still 3 lives.
    await page.getByRole('button', { name: 'Next' }).click()
    await expect(guessInput(page)).toBeEnabled()
    const next = await visibleHeading(page, playerNames)
    expect(next).not.toBe(name)
  })

  test('misses cost lives and the run ends after 3', async ({ page, guard }) => {
    await startRun(page)
    for (let life = 3; life >= 1; life--) {
      const name = await visibleHeading(page, playerNames)
      const college = collegeOfPlayer(name)
      if (life === 2) {
        // A skip is a miss too, and still reveals the answer.
        const answered = page.waitForResponse((r) => r.url().startsWith(`${API_URL}/game/guess`))
        await page.getByRole('button', { name: 'Skip' }).click()
        expect(JSON.parse((await answered).request().postData()!).guessed_college).toBe('')
      } else {
        await submitGuess(page, wrongColleges(college)[0])
      }
      await expect(page.getByRole('heading', { name: 'Not quite' })).toBeVisible()
      await expect(page.getByText(`${name} went to ${college}`)).toBeVisible()
      await expect(lives(page, life - 1)).toBeVisible()
      await page.getByRole('button', { name: life > 1 ? 'Next' : 'See results' }).click()
      if (life > 1) await expect(guessInput(page)).toBeEnabled()
    }
    await expect(page.getByRole('heading', { name: 'Game over' })).toBeVisible()
    await expect(page.getByText(/You scored\s*0/)).toBeVisible()
    await expect(page.getByRole('button', { name: 'Play again' })).toBeVisible()
    expectEvent(guard, { type: 'endless_end', score: 0, difficulty: 'medium' })
  })

  test('a second Skip while the first is still out costs one life, not two', async ({ page }) => {
    await startRun(page)
    let guesses = 0
    let release!: () => void
    const held = new Promise<void>((r) => (release = r))
    await page.route(`${API_URL}/game/guess`, async (route) => {
      guesses++
      await held
      await route.continue()
    })
    const skip = page.getByRole('button', { name: 'Skip' })
    await skip.click()
    await skip.click()
    release()
    await expect(page.getByRole('heading', { name: 'Not quite' })).toBeVisible()
    await expect(lives(page, 2)).toBeVisible()
    expect(guesses).toBe(1)
  })

  test('a difficulty change applies to the next run, never a stale round', async ({ page }) => {
    // Regression for a race where a round requested with the old settings
    // could still start after they changed. Settings are only on the start
    // and game-over screens, so check both hand the new difficulty to the
    // very next round.
    const nextRound = () =>
      page.waitForRequest((r) => r.url().startsWith(`${API_URL}/game/endless/next`))

    await choose(difficultyPicker(page), 'Hard')
    let request = nextRound()
    await startRun(page)
    expect(new URL((await request).url()).searchParams.get('difficulty')).toBe('hard')
    await expect(page.getByRole('button', { name: 'Show hint, 1 available' })).toBeVisible()

    for (let life = 3; life >= 1; life--) {
      await page.getByRole('button', { name: 'Skip' }).click()
      await page.getByRole('button', { name: life > 1 ? 'Next' : 'See results' }).click()
      if (life > 1) await expect(guessInput(page)).toBeEnabled()
    }
    await expect(page.getByRole('heading', { name: 'Game over' })).toBeVisible()

    await choose(difficultyPicker(page), 'Easy')
    request = nextRound()
    await startRun(page)
    expect(new URL((await request).url()).searchParams.get('difficulty')).toBe('easy')
    await expect(page.getByRole('button', { name: 'Show hint, 3 available' })).toBeVisible()
    // Easy only draws stars.
    const name = await visibleHeading(page, playerNames)
    expect(seed.players.find((p) => p.name === name)?.tier).toBe('star')
  })
})

test.describe('Mascot', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/')
    await switchMode(page, 'Mascot')
    await startRun(page)
  })

  test('a correct answer scores', async ({ page }) => {
    const prompt = await visibleHeading(page, mascotPrompts)
    const mascot = prompt.replace(/\?$/, '')
    const college = collegeOfMascot(mascot)
    // Medium shows the conference with the mascot.
    await expect(page.getByText(`Conference: ${seed.colleges[college].conference}`)).toBeVisible()

    await submitGuess(page, college, '/game/mascot/guess')
    await expect(page.getByRole('heading', { name: 'Correct!' })).toBeVisible()
    await expect(page.getByText(`Yes, the ${mascot} of ${college}`)).toBeVisible()
    await expect(scoreboard(page)).toContainText('Score 1')
  })

  test('a wrong answer reveals the school', async ({ page }) => {
    const prompt = await visibleHeading(page, mascotPrompts)
    const mascot = prompt.replace(/\?$/, '')
    const college = collegeOfMascot(mascot)

    await submitGuess(page, wrongColleges(college)[0], '/game/mascot/guess')
    await expect(page.getByRole('heading', { name: 'Not quite' })).toBeVisible()
    await expect(page.getByText(`the ${mascot} of ${college}`)).toBeVisible()
    await expect(lives(page, 2)).toBeVisible()
    await expect(scoreboard(page)).toContainText('Score 0')
  })
})

function expectEvent(guard: Guard, expected: Record<string, unknown>) {
  expect(guard.events).toContainEqual(expect.objectContaining(expected))
}

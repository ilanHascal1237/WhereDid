import type { Page } from '@playwright/test'
import {
  test,
  expect,
  collegeOfMascot,
  collegeOfPlayer,
  dailyPlayer,
  guessInput,
  openDaily,
  resultTicket,
  seed,
  submitGuess,
  switchMode,
  visibleHeading,
  wrongColleges,
} from './fixtures'

test('dark/light toggle switches the theme and is remembered', async ({ page }) => {
  await page.goto('/')
  const html = page.locator('html')
  // The page behind the app is the same felt green in both themes; the
  // surfaces (cards, dialogs) are what change.
  const background = () =>
    page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--surface').trim())
  await expect(html).not.toHaveAttribute('data-theme')
  const light = await background()

  await page.getByRole('button', { name: 'Switch to dark theme' }).click()
  await expect(html).toHaveAttribute('data-theme', 'dark')
  await expect(page.getByRole('button', { name: 'Switch to light theme' })).toBeVisible()
  await expect.poll(background).not.toBe(light)
  const dark = await background()

  await page.reload()
  await expect(html).toHaveAttribute('data-theme', 'dark')
  expect(await background()).toBe(dark)

  await page.getByRole('button', { name: 'Switch to light theme' }).click()
  await expect(html).toHaveAttribute('data-theme', 'light')
  await expect.poll(background).toBe(light)
})

test.describe('phone layout', () => {
  test.skip(({ viewport }) => (viewport?.width ?? 0) > 360, 'runs in the 360px project')

  async function expectNoHorizontalScroll(page: Page, where: string) {
    const { scrollWidth, clientWidth } = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
    }))
    expect(scrollWidth, `horizontal scroll on ${where}`).toBeLessThanOrEqual(clientWidth)
  }

  for (const theme of ['light', 'dark'] as const) {
    test(`no horizontal scroll at 360px in any mode (${theme})`, async ({ page }) => {
      await page.addInitScript((t) => window.localStorage.setItem('wheredid:theme', JSON.stringify(t)), theme)

      // Daily: board with hints, then the finished ticket.
      await openDaily(page)
      await page.getByRole('button', { name: 'Show hint, 2 available' }).click()
      await submitGuess(page, wrongColleges(dailyPlayer.college)[0])
      await expectNoHorizontalScroll(page, `Daily board (${theme})`)
      await submitGuess(page, dailyPlayer.college)
      await expect(resultTicket(page)).toBeVisible()
      await expectNoHorizontalScroll(page, `Daily ticket (${theme})`)

      await page.getByRole('button', { name: 'Stats' }).click()
      await expect(page.getByRole('dialog')).toBeVisible()
      await expectNoHorizontalScroll(page, `Stats dialog (${theme})`)
      await page.keyboard.press('Escape')

      // Endless: start screen, a round with a hint, the feedback panel.
      await switchMode(page, 'Endless')
      await expectNoHorizontalScroll(page, `Endless start (${theme})`)
      await page.getByRole('button', { name: 'Start' }).click()
      await expect(guessInput(page)).toBeEnabled()
      await page.getByRole('button', { name: /^Show hint, \d available$/ }).click()
      await guessInput(page).fill('Ala')
      await expect(page.getByRole('option').first()).toBeVisible()
      await expectNoHorizontalScroll(page, `Endless round with suggestions (${theme})`)
      const name = await visibleHeading(page, seed.players.map((p) => p.name))
      await submitGuess(page, collegeOfPlayer(name))
      await expect(page.getByRole('heading', { name: 'Correct!' })).toBeVisible()
      await expectNoHorizontalScroll(page, `Endless feedback (${theme})`)

      // Mascot: a round and its feedback.
      await switchMode(page, 'Mascot')
      await page.getByRole('button', { name: 'Start' }).click()
      await expect(guessInput(page)).toBeEnabled()
      await expectNoHorizontalScroll(page, `Mascot round (${theme})`)
      const prompt = await visibleHeading(
        page,
        Object.values(seed.colleges).map((c) => `${c.mascot}?`)
      )
      await submitGuess(page, wrongColleges(collegeOfMascot(prompt.slice(0, -1)))[0], '/game/mascot/guess')
      await expect(page.getByRole('heading', { name: 'Not quite' })).toBeVisible()
      await expectNoHorizontalScroll(page, `Mascot feedback (${theme})`)
    })
  }
})

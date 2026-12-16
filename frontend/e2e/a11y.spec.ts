import AxeBuilder from '@axe-core/playwright'
import type { Page } from '@playwright/test'
import {
  test,
  expect,
  dailyPlayer,
  guessInput,
  openDaily,
  resultTicket,
  submitGuess,
  switchMode,
  wrongColleges,
} from './fixtures'

/**
 * Known violations, reported to the owner and not fixed here because the fix
 * is a palette/design decision (docs/design-system.md). Each entry is one
 * rule on specific elements, never a whole rule, so anything new still fails.
 * Remove an entry once it's fixed; the test then guards against regressions.
 */
const KNOWN_ISSUES: { rule: string; html: RegExp; why: string }[] = [
  {
    rule: 'color-contrast',
    html: /class="locked-note"/,
    why: '--text-faint on the card: 2.6:1 light, 3.9:1 dark (needs 4.5:1 at 12px)',
  },
  {
    rule: 'color-contrast',
    html: /class="guess-text"|^<small>(Wrong|Correct)<\/small>$/,
    why:
      'guess rows: cream on brick #c1453a 4.3:1 (text) and 3.7:1 ("Wrong" at 90% opacity); ' +
      '"Correct" on grass #3f9d5d 3.0:1',
  },
  {
    rule: 'color-contrast',
    html: /class="rung-number"/,
    why: 'hint ladder numbers in the light theme: #5a6256 on #dfd9c6, 4.48:1',
  },
]

/**
 * Put the page in a resting state before a contrast check. Buttons animate
 * background-color on hover/press, and the pointer is usually still over
 * the button a test just clicked, so axe could sample a colour mid-transition
 * (ratios differed from run to run in CI). reducedMotion is also set in
 * playwright.config.ts; this makes it hold regardless of the app's CSS.
 */
async function settleForContrast(page: Page) {
  await page.mouse.move(0, 0)
  await page.addStyleTag({
    content:
      '*, *::before, *::after { transition: none !important; animation: none !important; }',
  })
  // Two frames so styles are recomputed after the hover ends.
  await page.evaluate(
    () => new Promise<void>((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))
  )
}

/** Fail on serious or critical axe violations; list them readably. */
async function expectNoSeriousViolations(page: Page, screen: string) {
  await settleForContrast(page)
  const { violations } = await new AxeBuilder({ page }).analyze()
  const serious = violations
    .filter((v) => v.impact === 'serious' || v.impact === 'critical')
    .flatMap((v) =>
      v.nodes
        .filter((n) => !KNOWN_ISSUES.some((k) => k.rule === v.id && k.html.test(n.html)))
        .map((n) => `${v.impact} ${v.id} on ${n.target.join(' ')}: ${n.any[0]?.message ?? v.help}`)
    )
  expect(serious, `axe violations on ${screen}`).toEqual([])
}

for (const theme of ['light', 'dark'] as const) {
  test.describe(`accessibility (${theme})`, () => {
    test.use({ colorScheme: theme })
    // Several full axe passes per test; slow on older laptops.
    test.slow()

    test('Daily board and result ticket', async ({ page }) => {
      await openDaily(page)
      await page.getByRole('button', { name: 'Show hint, 2 available' }).click()
      await submitGuess(page, wrongColleges(dailyPlayer.college)[0])
      await expectNoSeriousViolations(page, 'Daily board')

      await submitGuess(page, dailyPlayer.college)
      await expect(resultTicket(page)).toBeVisible()
      await expectNoSeriousViolations(page, 'Daily ticket')

      await page.getByRole('button', { name: 'Stats' }).click()
      await expect(page.getByRole('dialog')).toBeVisible()
      await expectNoSeriousViolations(page, 'Stats dialog')
    })

    test('Endless start, round and feedback', async ({ page }) => {
      await page.goto('/')
      await switchMode(page, 'Endless')
      await expectNoSeriousViolations(page, 'Endless start')
      await page.getByRole('button', { name: 'Start' }).click()
      await expect(guessInput(page)).toBeEnabled()
      await page.getByRole('button', { name: /^Show hint, \d available$/ }).click()
      await expectNoSeriousViolations(page, 'Endless round')
      await page.getByRole('button', { name: 'Skip' }).click()
      await expect(page.getByRole('heading', { name: 'Not quite' })).toBeVisible()
      await expectNoSeriousViolations(page, 'Endless feedback')
    })

    test('Mascot round', async ({ page }) => {
      await page.goto('/')
      await switchMode(page, 'Mascot')
      await page.getByRole('button', { name: 'Start' }).click()
      await expect(guessInput(page)).toBeEnabled()
      await expectNoSeriousViolations(page, 'Mascot round')
    })
  })
}

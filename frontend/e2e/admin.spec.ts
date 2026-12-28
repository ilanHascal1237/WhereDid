import type { Page } from '@playwright/test'
import { ADMIN_TOKEN } from './env'
import { test, expect, dailyPlayer, openDaily, submitGuess, switchMode, wrongColleges } from './fixtures'

async function unlock(page: Page, token: string) {
  await page.goto('/#admin')
  await page.getByLabel('Admin token').fill(token)
  await page.getByRole('button', { name: 'Unlock' }).click()
}

/** Play a little so the admin views have requests, logs and traces. */
async function makeTraffic(page: Page) {
  await openDaily(page)
  await submitGuess(page, wrongColleges(dailyPlayer.college)[0])
}

test.describe('Admin', () => {
  test('is not linked from the game', async ({ page }) => {
    await page.goto('/')
    for (const mode of ['Daily', 'Endless', 'Mascot'] as const) {
      await switchMode(page, mode)
      const hrefs = await page.locator('a[href]').evaluateAll((as) => as.map((a) => a.getAttribute('href')))
      expect(hrefs.filter((h) => /admin/i.test(h ?? ''))).toEqual([])
      await expect(page.getByText(/admin/i)).toHaveCount(0)
    }
    await page.getByRole('button', { name: 'How to play' }).click()
    await expect(page.getByRole('dialog').getByText(/admin/i)).toHaveCount(0)
  })

  test('a wrong token shows an error', async ({ page, guard }) => {
    guard.allowConsoleError(/status of 401/)
    await unlock(page, 'not-the-token')
    await expect(page.getByText('That token was rejected.')).toBeVisible()
    await expect(page.getByRole('tab')).toHaveCount(0)
  })

  test('the right token opens every tab without errors', async ({ page }) => {
    await makeTraffic(page)
    await unlock(page, ADMIN_TOKEN)

    const tabs: [string, RegExp][] = [
      ['Overview', /^Today so far$/],
      ['Players & games', /^Daily active players$/],
      ['Requests', /^Routes · last/],
      ['Logs', /./],
      ['Traces', /^Recent traces/],
    ]
    for (const [tab, heading] of tabs) {
      await page.getByRole('tab', { name: tab }).click()
      await expect(page.getByRole('tab', { name: tab })).toHaveAttribute('aria-selected', 'true')
      if (tab === 'Logs') {
        await expect(page.getByRole('button', { name: /GET \/game\/daily-challenge 200/ }).first()).toBeVisible()
      } else {
        await expect(page.getByRole('heading', { name: heading }).first()).toBeVisible()
      }
      await expect(page.locator('.admin-error')).toHaveCount(0)
    }
    await expect(page.getByRole('cell', { name: /daily-challenge/ }).first()).toBeVisible()
  })

  test('the Overview charts draw visible marks', async ({ page }) => {
    await makeTraffic(page)
    await unlock(page, ADMIN_TOKEN)

    // The e2e server has just started, so a chart can hold a single minute:
    // that's drawn as a dot, and two or more as a line.
    const requests = page.getByRole('img', { name: 'Requests per minute' })
    const mark = requests.locator('path[stroke], circle').last()
    await expect(mark).toBeVisible()
    // An undefined CSS variable leaves the mark "none": it's in the DOM but
    // invisible, which is how these charts once broke.
    const colors = await requests
      .locator('path[stroke]')
      .evaluateAll((els) => els.map((el) => getComputedStyle(el).stroke))
    expect(colors).toHaveLength(1)
    expect(colors[0]).toMatch(/^rgb\(/)

    // The last bar is always today, by the server's game date.
    const active = page.getByRole('img', { name: 'Daily active players over the last 14 days' })
    await expect(active.getByText('Today')).toBeVisible()

    await page.getByRole('button', { name: 'Last 24 h' }).click()
    await expect(page.getByRole('img', { name: 'Requests per 30 min' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Last 24 h' })).toHaveAttribute('aria-pressed', 'true')
  })

  test('a log line links to its trace', async ({ page }) => {
    await makeTraffic(page)
    await unlock(page, ADMIN_TOKEN)
    await page.getByRole('tab', { name: 'Logs' }).click()

    const line = page.getByRole('button', { name: /POST \/game\/guess 200/ }).first()
    await line.click()
    await page.getByRole('button', { name: 'open trace →' }).click()

    await expect(page.getByRole('tab', { name: 'Traces' })).toHaveAttribute('aria-selected', 'true')
    await expect(page.getByRole('heading', { name: /\/game\/guess/ })).toBeVisible()
    await expect(page.getByRole('table', { name: 'Span waterfall' })).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Logs in this trace' })).toBeVisible()
    await expect(page.getByText(/POST \/game\/guess 200/).first()).toBeVisible()
  })

  test('the Saved view reads traces back from the database', async ({ page }) => {
    await makeTraffic(page)
    await unlock(page, ADMIN_TOKEN)
    await page.getByRole('tab', { name: 'Traces' }).click()

    // The writer saves in batches every few seconds; flip views to refetch.
    await expect(async () => {
      await page.getByRole('button', { name: 'Recent', exact: true }).click()
      await page.getByRole('button', { name: 'Saved', exact: true }).click()
      await expect(page.getByRole('cell', { name: /POST \/game\/guess/ }).first()).toBeVisible({ timeout: 2000 })
    }).toPass({ timeout: 20000 })
    await expect(page.getByRole('heading', { name: /^Saved traces/ })).toBeVisible()
    await expect(page.locator('.admin-error')).toHaveCount(0)

    await page.getByRole('cell', { name: /POST \/game\/guess/ }).first().click()
    await expect(page.getByRole('table', { name: 'Span waterfall' })).toBeVisible()
  })
})

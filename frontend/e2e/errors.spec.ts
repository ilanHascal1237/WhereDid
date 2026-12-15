import { test, expect, API_URL, WEB_URL, guessInput } from './fixtures'

test.describe('API errors', () => {
  test('API unreachable: shows "can\'t reach the server" and recovers', async ({ page, guard }) => {
    guard.allowConsoleError(/net::ERR_CONNECTION_REFUSED/)
    guard.allowConsoleError(/Network Error/) // the app logs the failed request
    await page.route(`${API_URL}/**`, (route) => route.abort('connectionrefused'))

    await page.goto('/')
    const alert = page.getByRole('alert')
    await expect(alert.getByRole('heading', { name: "Can't reach the server" })).toBeVisible()
    await expect(alert).toContainText('not responding')
    await expect(alert.getByText(/Retrying automatically in \d+s/)).toBeVisible()

    await page.unroute(`${API_URL}/**`)
    await alert.getByRole('button', { name: 'Try again' }).click()
    await expect(guessInput(page)).toBeEnabled()
    await expect(page.getByRole('alert')).toHaveCount(0)
  })

  test('503 while data syncs: shows the warming-up state and recovers', async ({ page, guard }) => {
    guard.allowConsoleError(/status of 503/)
    guard.allowConsoleError(/status code 503/) // the app logs the failed request
    // The real API answers 503 like this when it has no players yet.
    await page.route(`${API_URL}/game/daily-challenge?*`, (route) =>
      route.fulfill({
        status: 503,
        headers: { 'Access-Control-Allow-Origin': WEB_URL },
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Data is still syncing. Please try again shortly.' }),
      })
    )

    await page.goto('/')
    const alert = page.getByRole('alert')
    await expect(alert.getByRole('heading', { name: 'Warming up' })).toBeVisible()
    await expect(alert).toContainText('Data is still syncing. Please try again shortly.')

    await page.unroute(`${API_URL}/game/daily-challenge?*`)
    await alert.getByRole('button', { name: 'Try again' }).click()
    await expect(guessInput(page)).toBeEnabled()
  })
})

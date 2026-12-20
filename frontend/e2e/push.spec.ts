import crypto from 'node:crypto'
import type { BrowserContext, Page, Request } from '@playwright/test'
import {
  test,
  expect,
  API_URL,
  dailyPlayer,
  openDaily,
  resultTicket,
  submitGuess,
} from './fixtures'
import { VAPID_PUBLIC_KEY } from './env'

/**
 * Daily reminder push notifications: the installable-app basics (manifest,
 * service worker), the Reminders switch, iPhone Add to Home Screen steps,
 * and the offer under the Daily result.
 *
 * Headless Chromium has no connection to a real push service, and the
 * headless shell CI uses always reports notification permission as
 * "denied", even after grantPermissions(). So PushManager is replaced with
 * a stand-in that hands out a subscription on a fake FCM endpoint with real
 * P-256 keys (the API validates them), and Notification.permission reads
 * "granted". The API stores the subscription like any other; nothing is
 * ever sent to a push service.
 * Delivery itself is covered by backend/tests/test_push.py.
 */

const IPHONE_SAFARI =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Mobile/15E148 Safari/604.1'

function subscriptionKeys() {
  const ecdh = crypto.createECDH('prime256v1')
  ecdh.generateKeys()
  return {
    p256dh: ecdh.getPublicKey().toString('base64url'),
    auth: crypto.randomBytes(16).toString('base64url'),
  }
}

/**
 * Stand-in PushManager, with notification permission already granted. The
 * subscription survives reloads (localStorage).
 */
async function stubPushService(context: BrowserContext) {
  await context.addInitScript(grantNotifications)
  await context.addInitScript((keys) => {
    const KEY = 'e2e:push-subscription'
    const make = (endpoint: string, appKey: string | null) => ({
      endpoint,
      expirationTime: null,
      options: { userVisibleOnly: true, applicationServerKey: appKey },
      toJSON: () => ({ endpoint, expirationTime: null, keys }),
      getKey: () => null,
      unsubscribe: async () => {
        localStorage.removeItem(KEY)
        return true
      },
    })
    const saved = () => {
      const raw = localStorage.getItem(KEY)
      return raw ? JSON.parse(raw) : null
    }
    PushManager.prototype.getSubscription = async function () {
      const s = saved()
      return (s ? make(s.endpoint, s.appKey) : null) as unknown as PushSubscription
    }
    PushManager.prototype.subscribe = async function (options?: PushSubscriptionOptionsInit) {
      const bytes = new Uint8Array(options?.applicationServerKey as ArrayBuffer)
      const appKey = btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
      const endpoint = `https://fcm.googleapis.com/fcm/send/e2e-${Math.random().toString(36).slice(2)}`
      localStorage.setItem(KEY, JSON.stringify({ endpoint, appKey }))
      return make(endpoint, appKey) as unknown as PushSubscription
    }
  }, subscriptionKeys())
}

/** Notification permission reads "granted" (the headless shell can't grant it). */
function grantNotifications() {
  Object.defineProperty(Notification, 'permission', { configurable: true, get: () => 'granted' })
  Notification.requestPermission = async () => 'granted'
}

const isPush = (path: string) => (r: Request) =>
  r.url() === `${API_URL}/push/${path}` && r.method() === 'POST'

const bell = (page: Page) => page.getByRole('button', { name: 'Daily reminder' })
const dialog = (page: Page) => page.getByRole('dialog', { name: 'Daily reminder' })
const reminderSwitch = (page: Page) => page.getByRole('switch', { name: 'Daily reminder' })

async function openReminders(page: Page) {
  await page.goto('/')
  await bell(page).click()
  await expect(dialog(page)).toBeVisible()
}

test.describe('Installable app', () => {
  test('links a manifest with home-screen icons', async ({ page, request }) => {
    await page.goto('/')
    const href = await page.locator('link[rel="manifest"]').getAttribute('href')
    const manifest = await (await request.get(href!)).json()
    expect(manifest).toMatchObject({ name: 'WhereDid', display: 'standalone', start_url: expect.stringMatching(/^\//) })
    const sizes = manifest.icons.map((i: { sizes: string }) => i.sizes)
    expect(sizes).toEqual(expect.arrayContaining(['192x192', '512x512']))
    expect(manifest.icons.some((i: { purpose: string }) => i.purpose === 'maskable')).toBe(true)
    for (const icon of manifest.icons) {
      const res = await request.get(icon.src)
      expect(res.status(), icon.src).toBe(200)
    }
    const touchIcon = await page.locator('link[rel="apple-touch-icon"]').getAttribute('href')
    expect((await request.get(touchIcon!)).headers()['content-type']).toContain('image/png')
  })

  test('registers the service worker for the whole site', async ({ page }) => {
    await page.goto('/')
    const scope = await page.evaluate(async () => (await navigator.serviceWorker.ready).scope)
    expect(scope).toBe(new URL('/', page.url()).href)
  })
})

test.describe('Reminders switch', () => {
  test.beforeEach(async ({ context }) => {
    await stubPushService(context)
  })

  test('turn on, change the time, survive a reload, turn off', async ({ page }) => {
    await openReminders(page)
    await expect(reminderSwitch(page)).toHaveAttribute('aria-checked', 'false')
    await expect(page.getByLabel('Remind me at')).toHaveValue('9')

    const subscribed = page.waitForRequest(isPush('subscribe'))
    await reminderSwitch(page).click()
    const body = (await subscribed).postDataJSON()
    expect(body).toMatchObject({
      timeZone: 'America/New_York',
      hour: 9,
      streak: { count: 0, lastWonDate: null },
      lastPlayedDate: null,
    })
    expect(body.subscription.endpoint).toMatch(/^https:\/\/fcm\.googleapis\.com\/fcm\/send\/e2e-/)
    expect((await (await subscribed).response())!.status()).toBe(204)
    await expect(reminderSwitch(page)).toHaveAttribute('aria-checked', 'true')
    await expect(dialog(page).getByRole('status')).toContainText("You'll get a reminder at 9 AM")
    await expect(page.getByRole('button', { name: 'Send a test notification' })).toBeVisible()

    // The subscription was made with the API's key.
    const appKey = await page.evaluate(() => JSON.parse(localStorage.getItem('e2e:push-subscription')!).appKey)
    expect(appKey).toBe(VAPID_PUBLIC_KEY)

    const moved = page.waitForRequest(isPush('subscribe'))
    await page.getByLabel('Remind me at').selectOption('7')
    expect((await moved).postDataJSON()).toMatchObject({ hour: 7, subscription: { endpoint: body.subscription.endpoint } })
    await expect(dialog(page).getByRole('status')).toContainText('Reminder time changed to 7 AM')

    // A reload refreshes the server's copy and still shows it on.
    const refreshed = page.waitForRequest(isPush('subscribe'))
    await page.reload()
    expect((await refreshed).postDataJSON()).toMatchObject({ hour: 7 })
    await bell(page).click()
    await expect(reminderSwitch(page)).toHaveAttribute('aria-checked', 'true')
    await expect(page.getByLabel('Remind me at')).toHaveValue('7')

    const unsubscribed = page.waitForRequest(isPush('unsubscribe'))
    await reminderSwitch(page).click()
    expect((await unsubscribed).postDataJSON()).toEqual({ endpoint: body.subscription.endpoint })
    expect((await (await unsubscribed).response())!.status()).toBe(204)
    await expect(reminderSwitch(page)).toHaveAttribute('aria-checked', 'false')
    await expect(page.getByRole('button', { name: 'Send a test notification' })).toBeHidden()
    expect(await page.evaluate(() => localStorage.getItem('e2e:push-subscription'))).toBeNull()
  })

  test('finishing a Daily updates the reminder with the streak', async ({ page }) => {
    await openReminders(page)
    await reminderSwitch(page).click()
    await expect(reminderSwitch(page)).toHaveAttribute('aria-checked', 'true')
    await page.getByRole('button', { name: 'Close' }).click()

    const { date } = await openDaily(page)
    const synced = page.waitForRequest(
      (r) => isPush('subscribe')(r) && r.postDataJSON().lastPlayedDate === date
    )
    await submitGuess(page, dailyPlayer.college)
    expect((await synced).postDataJSON()).toMatchObject({
      lastPlayedDate: date,
      streak: { count: 1, lastWonDate: date },
    })
    // Already on, so no "remind me" offer under the result.
    await expect(resultTicket(page)).toBeVisible()
    await expect(page.getByText('Want a nudge when the next player is up?')).toBeHidden()
  })

  test('blocked notifications explain how to allow them', async ({ page, context }) => {
    // Registered after the stub's "granted", so this one wins.
    await context.addInitScript(() => {
      Object.defineProperty(Notification, 'permission', { configurable: true, get: () => 'denied' })
    })
    await openReminders(page)
    await expect(dialog(page).getByText('Notifications are blocked for WhereDid')).toBeVisible()
    await expect(reminderSwitch(page)).toBeHidden()
  })
})

test.describe('Remind me offer under the Daily result', () => {
  test.beforeEach(async ({ context }) => {
    await stubPushService(context)
  })

  test('opens the Reminders tab, or goes away for good', async ({ page }) => {
    await openDaily(page)
    await submitGuess(page, dailyPlayer.college)
    const offer = page.getByText('Want a nudge when the next player is up?')
    await expect(offer).toBeVisible()

    await resultTicket(page).getByRole('button', { name: 'Remind me' }).click()
    await expect(dialog(page)).toBeVisible()
    await expect(reminderSwitch(page)).toBeVisible()
    await page.getByRole('button', { name: 'Close' }).click()

    await resultTicket(page).getByRole('button', { name: 'No thanks' }).click()
    await expect(offer).toBeHidden()
    await page.reload()
    await expect(resultTicket(page)).toBeVisible()
    await expect(offer).toBeHidden()
  })
})

test.describe('iPhone in Safari', () => {
  test.use({ userAgent: IPHONE_SAFARI, hasTouch: true })

  test('shows the Add to Home Screen steps instead of the switch', async ({ page }) => {
    await openReminders(page)
    const steps = dialog(page).getByRole('list')
    await expect(dialog(page).getByRole('heading', { name: 'First, add WhereDid to your Home Screen' })).toBeVisible()
    await expect(steps.getByRole('listitem')).toHaveCount(4)
    await expect(steps).toContainText('Share')
    await expect(steps).toContainText('Add to Home Screen')
    await expect(reminderSwitch(page)).toBeHidden()
    await expect(dialog(page).getByText('open this page in Safari')).toBeHidden()
  })
})

test('the reminder notification opens Daily', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('wheredid:mode', JSON.stringify('endless')))
  await page.goto('/?mode=daily&utm_source=push')
  await expect(page.getByRole('radio', { name: 'Daily', exact: true })).toBeChecked()
  await expect(page).toHaveURL(/\/$/)
})

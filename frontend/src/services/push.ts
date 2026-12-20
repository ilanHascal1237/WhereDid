import { api } from './gameService'
import { loadJSON, saveJSON } from './storage'
import { loadStreak, Streak } from './stats'

/**
 * Daily reminder push notifications (opt-in). See docs/push-notifications.md.
 *
 * The browser's PushSubscription is the source of truth for "on"; the
 * saved settings only remember the chosen hour and that the player turned
 * reminders on here, so the app knows to keep the server's copy fresh
 * (streak, last game played, time zone) after each Daily.
 */

export const REMINDER_KEY = 'wheredid:reminders'
export const DEFAULT_HOUR = 9
export const HOURS = Array.from({ length: 17 }, (_, i) => i + 6) // 6 AM to 10 PM

export interface ReminderSettings {
  on: boolean
  hour: number
}

export const loadReminderSettings = (): ReminderSettings => {
  const saved = loadJSON<Partial<ReminderSettings>>(REMINDER_KEY, {})
  const hour = typeof saved.hour === 'number' && HOURS.includes(saved.hour) ? saved.hour : DEFAULT_HOUR
  return { on: saved.on === true, hour }
}

export const saveReminderSettings = (s: ReminderSettings) => saveJSON(REMINDER_KEY, s)

export const formatHour = (hour: number) => {
  const h = hour % 12 === 0 ? 12 : hour % 12
  return `${h} ${hour < 12 ? 'AM' : 'PM'}`
}

// --- what this browser can do ----------------------------------------------

export type Platform = 'ios' | 'android' | 'other'

export interface BrowserEnv {
  userAgent: string
  maxTouchPoints: number
  standalone: boolean
  hasServiceWorker: boolean
  hasPushManager: boolean
  hasNotification: boolean
}

export function readBrowserEnv(): BrowserEnv {
  const nav = typeof navigator !== 'undefined' ? navigator : undefined
  const standalone =
    (typeof window !== 'undefined' &&
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(display-mode: standalone)').matches) ||
    (nav as Navigator & { standalone?: boolean } | undefined)?.standalone === true
  return {
    userAgent: nav?.userAgent ?? '',
    maxTouchPoints: nav?.maxTouchPoints ?? 0,
    standalone,
    hasServiceWorker: !!nav && 'serviceWorker' in nav,
    hasPushManager: typeof window !== 'undefined' && 'PushManager' in window,
    hasNotification: typeof window !== 'undefined' && 'Notification' in window,
  }
}

export function detectPlatform(env: Pick<BrowserEnv, 'userAgent' | 'maxTouchPoints'>): Platform {
  const ua = env.userAgent
  if (/iPhone|iPad|iPod/.test(ua)) return 'ios'
  // iPadOS 13+ reports itself as a Mac; a touch screen gives it away.
  if (/Macintosh/.test(ua) && env.maxTouchPoints > 1) return 'ios'
  if (/Android/.test(ua)) return 'android'
  return 'other'
}

/**
 * What the reminder panel should offer:
 * - 'supported': the switch works here.
 * - 'ios-install': iPhone/iPad in a browser tab. Web push only works once
 *   the site is added to the Home Screen and opened from there (iOS 16.4+).
 * - 'ios-old': opened from the Home Screen but no push support (iOS < 16.4).
 * - 'unsupported': some other browser without web push.
 */
export type PushSupport = 'supported' | 'ios-install' | 'ios-old' | 'unsupported'

export function pushSupport(env: BrowserEnv): PushSupport {
  const platform = detectPlatform(env)
  const capable = env.hasServiceWorker && env.hasPushManager && env.hasNotification
  if (platform === 'ios') {
    if (!env.standalone) return 'ios-install'
    return capable ? 'supported' : 'ios-old'
  }
  return capable ? 'supported' : 'unsupported'
}

/** In-app browsers (Instagram, TikTok, ...) on iPhone can't add to Home Screen. */
export function isIosSafari(userAgent: string): boolean {
  return /iPhone|iPad|iPod|Macintosh/.test(userAgent) && !/CriOS|FxiOS|EdgiOS|Instagram|FBAN|FBAV|TikTok|GSA\//.test(userAgent)
}

// --- server ----------------------------------------------------------------

export interface PushConfig {
  enabled: boolean
  publicKey: string | null
}

let configPromise: Promise<PushConfig> | null = null

/** GET /push/config, once per page load. A failure reads as "off". */
export function getPushConfig(): Promise<PushConfig> {
  if (!configPromise) {
    configPromise = api
      .get('/push/config')
      .then((r) => {
        const d = r.data
        return {
          enabled: d?.enabled === true && typeof d.publicKey === 'string',
          publicKey: typeof d?.publicKey === 'string' ? d.publicKey : null,
        }
      })
      .catch(() => {
        configPromise = null // try again next time
        return { enabled: false, publicKey: null }
      })
  }
  return configPromise
}

export function resetPushConfigCache() {
  configPromise = null
}

/** base64url VAPID public key to the bytes pushManager.subscribe() wants. */
export function urlBase64ToUint8Array(base64: string): Uint8Array<ArrayBuffer> {
  const padded = (base64 + '='.repeat((4 - (base64.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/')
  const raw = atob(padded)
  const out = new Uint8Array(new ArrayBuffer(raw.length))
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i)
  return out
}

export function deviceTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'America/New_York'
  } catch {
    return 'America/New_York'
  }
}

/** The newest finished Daily's date, from the saved results. */
export function lastPlayedDate(): string | null {
  const results = loadJSON<Record<string, unknown>>('wheredid:dailyResults', {})
  const dates = Object.keys(results).filter((d) => /^\d{4}-\d{2}-\d{2}$/.test(d))
  return dates.length ? dates.sort()[dates.length - 1] : null
}

export interface SubscribeBody {
  subscription: PushSubscriptionJSON
  timeZone: string
  hour: number
  streak: { count: number; lastWonDate: string | null }
  lastPlayedDate: string | null
}

export function buildSubscribeBody(
  subscription: PushSubscriptionJSON,
  hour: number,
  streak: Streak = loadStreak(),
  played: string | null = lastPlayedDate(),
  timeZone: string = deviceTimeZone()
): SubscribeBody {
  return {
    subscription: { endpoint: subscription.endpoint, keys: subscription.keys },
    timeZone,
    hour,
    streak: { count: streak.count || 0, lastWonDate: streak.lastWonDate ?? null },
    lastPlayedDate: played,
  }
}

// --- the browser side ------------------------------------------------------

export async function registerServiceWorker(): Promise<ServiceWorkerRegistration | null> {
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return null
  try {
    return await navigator.serviceWorker.register('/sw.js', { scope: '/' })
  } catch {
    return null
  }
}

async function registration(): Promise<ServiceWorkerRegistration | null> {
  if (!('serviceWorker' in navigator)) return null
  const existing = await navigator.serviceWorker.getRegistration('/')
  return existing ?? (await registerServiceWorker())
}

export async function currentSubscription(): Promise<PushSubscription | null> {
  try {
    const reg = await registration()
    return (await reg?.pushManager.getSubscription()) ?? null
  } catch {
    return null
  }
}

export type EnableResult = 'on' | 'denied' | 'dismissed' | 'unavailable' | 'error'

/**
 * Turn reminders on. Must run from a tap: iOS only shows the permission
 * prompt in response to one.
 */
export async function enableReminders(hour: number): Promise<EnableResult> {
  const config = await getPushConfig()
  if (!config.enabled || !config.publicKey) return 'unavailable'
  if (!('Notification' in window)) return 'unavailable'
  let permission = Notification.permission
  if (permission === 'default') permission = await Notification.requestPermission()
  if (permission === 'denied') return 'denied'
  if (permission !== 'granted') return 'dismissed'
  try {
    const reg = await registration()
    if (!reg) return 'unavailable'
    await navigator.serviceWorker.ready
    let sub = await reg.pushManager.getSubscription()
    if (!sub) {
      sub = await reg.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(config.publicKey),
      })
    }
    await api.post('/push/subscribe', buildSubscribeBody(sub.toJSON(), hour))
    saveReminderSettings({ on: true, hour })
    return 'on'
  } catch (err) {
    console.error('Could not turn on reminders:', err)
    return 'error'
  }
}

export async function disableReminders(): Promise<void> {
  const settings = loadReminderSettings()
  saveReminderSettings({ ...settings, on: false })
  const sub = await currentSubscription()
  if (!sub) return
  const endpoint = sub.endpoint
  try {
    await sub.unsubscribe()
  } catch {
    // The server copy is removed below either way.
  }
  try {
    await api.post('/push/unsubscribe', { endpoint })
  } catch {
    // Unreachable server: the push service will answer 410 for the old
    // endpoint, and the server deletes it on the next send.
  }
}

export async function sendTestReminder(): Promise<boolean> {
  const sub = await currentSubscription()
  if (!sub) return false
  try {
    await api.post('/push/test', { endpoint: sub.endpoint })
    return true
  } catch {
    return false
  }
}

/**
 * Keep the server's copy current: after a Daily (new streak, played today)
 * and on app start (time zone, a rotated subscription). Quiet: does nothing
 * unless reminders were turned on here and permission still stands.
 */
export async function syncReminders(): Promise<void> {
  const settings = loadReminderSettings()
  if (!settings.on) return
  if (!('Notification' in window) || Notification.permission !== 'granted') return
  const config = await getPushConfig()
  if (!config.enabled || !config.publicKey) return
  try {
    let sub = await currentSubscription()
    if (!sub) {
      // The browser dropped it (expired, cleared site data): get a new one.
      const reg = await registration()
      if (!reg) return
      sub = await reg.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(config.publicKey),
      })
    }
    await api.post('/push/subscribe', buildSubscribeBody(sub.toJSON(), settings.hour))
  } catch {
    // Best effort; tried again on the next game or visit.
  }
}

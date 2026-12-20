import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  BrowserEnv,
  buildSubscribeBody,
  detectPlatform,
  formatHour,
  HOURS,
  isIosSafari,
  lastPlayedDate,
  loadReminderSettings,
  pushSupport,
  REMINDER_KEY,
  urlBase64ToUint8Array,
} from './push'

const IPHONE_SAFARI =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Mobile/15E148 Safari/604.1'
const IPHONE_CHROME =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/131.0.6778.73 Mobile/15E148 Safari/604.1'
const IPHONE_INSTAGRAM =
  'Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 Instagram 361.0.0.35.82'
const IPAD_DESKTOP_MODE =
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.2 Safari/605.1.15'
const ANDROID_CHROME =
  'Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36'
const DESKTOP_CHROME =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'

const env = (overrides: Partial<BrowserEnv>): BrowserEnv => ({
  userAgent: DESKTOP_CHROME,
  maxTouchPoints: 0,
  standalone: false,
  hasServiceWorker: true,
  hasPushManager: true,
  hasNotification: true,
  ...overrides,
})

const storage = (data: Record<string, string>) => {
  vi.stubGlobal('window', {
    localStorage: {
      getItem: (k: string) => data[k] ?? null,
      setItem: (k: string, v: string) => {
        data[k] = v
      },
    },
  })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('detectPlatform', () => {
  it('spots iPhone, iPad in desktop mode, and Android', () => {
    expect(detectPlatform({ userAgent: IPHONE_SAFARI, maxTouchPoints: 5 })).toBe('ios')
    expect(detectPlatform({ userAgent: IPAD_DESKTOP_MODE, maxTouchPoints: 5 })).toBe('ios')
    expect(detectPlatform({ userAgent: ANDROID_CHROME, maxTouchPoints: 5 })).toBe('android')
  })

  it('treats a Mac without a touch screen as a computer', () => {
    expect(detectPlatform({ userAgent: IPAD_DESKTOP_MODE, maxTouchPoints: 0 })).toBe('other')
    expect(detectPlatform({ userAgent: DESKTOP_CHROME, maxTouchPoints: 0 })).toBe('other')
  })
})

describe('pushSupport', () => {
  it('asks iPhone players in a browser tab to add to Home Screen first', () => {
    // Safari exposes no PushManager in a tab.
    expect(pushSupport(env({ userAgent: IPHONE_SAFARI, maxTouchPoints: 5, hasPushManager: false }))).toBe(
      'ios-install'
    )
    // Even if it did, push only works from the Home Screen app.
    expect(pushSupport(env({ userAgent: IPHONE_SAFARI, maxTouchPoints: 5 }))).toBe('ios-install')
  })

  it('works from the iPhone Home Screen app on iOS 16.4+', () => {
    expect(pushSupport(env({ userAgent: IPHONE_SAFARI, maxTouchPoints: 5, standalone: true }))).toBe(
      'supported'
    )
  })

  it('flags an old iOS opened from the Home Screen', () => {
    expect(
      pushSupport(env({ userAgent: IPHONE_SAFARI, maxTouchPoints: 5, standalone: true, hasPushManager: false }))
    ).toBe('ios-old')
  })

  it('works straight from the browser on Android and computers', () => {
    expect(pushSupport(env({ userAgent: ANDROID_CHROME, maxTouchPoints: 5 }))).toBe('supported')
    expect(pushSupport(env({}))).toBe('supported')
  })

  it('reports browsers without web push', () => {
    expect(pushSupport(env({ hasServiceWorker: false }))).toBe('unsupported')
    expect(pushSupport(env({ hasNotification: false }))).toBe('unsupported')
  })
})

describe('isIosSafari', () => {
  it('is true for Safari only', () => {
    expect(isIosSafari(IPHONE_SAFARI)).toBe(true)
    expect(isIosSafari(IPAD_DESKTOP_MODE)).toBe(true)
    expect(isIosSafari(IPHONE_CHROME)).toBe(false)
    expect(isIosSafari(IPHONE_INSTAGRAM)).toBe(false)
  })
})

describe('urlBase64ToUint8Array', () => {
  it('decodes base64url without padding', () => {
    expect([...urlBase64ToUint8Array('AQID-_8')]).toEqual([1, 2, 3, 251, 255])
  })

  it('gives the 65 bytes of a VAPID public key', () => {
    const key = 'BMeHTGUTGaWnx0GOkUspgBy_Z1ue_2HLNi3DRKkKRfzyeOh7ByDFrbli8ZW7x5wVzDrvIfg9eiEQ4oR0ZtkcCaY'
    const bytes = urlBase64ToUint8Array(key)
    expect(bytes.length).toBe(65)
    expect(bytes[0]).toBe(4)
  })
})

describe('formatHour', () => {
  it('uses a 12-hour clock', () => {
    expect(formatHour(6)).toBe('6 AM')
    expect(formatHour(9)).toBe('9 AM')
    expect(formatHour(12)).toBe('12 PM')
    expect(formatHour(22)).toBe('10 PM')
  })

  it('offers 6 AM to 10 PM, the range the server accepts', () => {
    expect(HOURS[0]).toBe(6)
    expect(HOURS[HOURS.length - 1]).toBe(22)
  })
})

describe('loadReminderSettings', () => {
  it('defaults to off at 9 AM', () => {
    storage({})
    expect(loadReminderSettings()).toEqual({ on: false, hour: 9 })
  })

  it('reads saved settings and ignores a bad hour', () => {
    storage({ [REMINDER_KEY]: JSON.stringify({ on: true, hour: 7 }) })
    expect(loadReminderSettings()).toEqual({ on: true, hour: 7 })
    storage({ [REMINDER_KEY]: JSON.stringify({ on: true, hour: 3 }) })
    expect(loadReminderSettings()).toEqual({ on: true, hour: 9 })
  })

  it('is off when storage is blocked', () => {
    expect(loadReminderSettings()).toEqual({ on: false, hour: 9 })
  })
})

describe('lastPlayedDate', () => {
  it('is the newest finished Daily', () => {
    storage({
      'wheredid:dailyResults': JSON.stringify({ '2026-12-18': {}, '2026-12-20': {}, '2026-12-19': {} }),
    })
    expect(lastPlayedDate()).toBe('2026-12-20')
  })

  it('is null with no games', () => {
    storage({})
    expect(lastPlayedDate()).toBeNull()
  })
})

describe('buildSubscribeBody', () => {
  it('sends only what the reminder needs', () => {
    const sub = {
      endpoint: 'https://fcm.googleapis.com/fcm/send/abc',
      expirationTime: null,
      keys: { p256dh: 'BKey', auth: 'auth' },
    }
    expect(
      buildSubscribeBody(sub, 8, { count: 3, lastWonDate: '2026-12-19', best: 9 }, '2026-12-19', 'America/Chicago')
    ).toEqual({
      subscription: { endpoint: sub.endpoint, keys: sub.keys },
      timeZone: 'America/Chicago',
      hour: 8,
      streak: { count: 3, lastWonDate: '2026-12-19' },
      lastPlayedDate: '2026-12-19',
    })
  })
})

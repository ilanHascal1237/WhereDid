import { gameService } from './gameService'
import { DEFAULT_GAME_TZ } from './time'

/**
 * The server's "today" (the Daily's date in GAME_TZ) for screens other than
 * Daily, such as the stats dialog opened from Endless or Mascot. Judging the
 * streak needs it: after a missed day the streak is 0, and only the server
 * says which day it is (the device clock may be wrong).
 *
 * Kept in memory for the session and asked for at most once per game day:
 * the Daily page reports each challenge date it loads, and otherwise one
 * /ready request answers. The device clock only decides when a remembered
 * date may be stale (its own game day changed), never the date itself.
 */

/** "YYYY-MM-DD" for `now` in `timeZone`, by the device clock. Null if Intl fails. */
export function deviceGameDay(now: Date = new Date(), timeZone = DEFAULT_GAME_TZ): string | null {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).formatToParts(now)
    const get = (type: string) => parts.find((p) => p.type === type)?.value
    return `${get('year')}-${get('month')}-${get('day')}`
  } catch {
    return null
  }
}

let known: { date: string; seenOn: string | null } | null = null
let pending: Promise<string | null> | null = null

/**
 * Record the server's today, e.g. from a Daily challenge response. Never
 * moves back within a device day (a late response for the day before).
 */
export function rememberServerToday(date: string, now: Date = new Date()) {
  const seenOn = deviceGameDay(now)
  if (known && known.seenOn === seenOn && known.date > date) return
  known = { date, seenOn }
}

/**
 * The remembered server today, unless it may be stale: the device's game
 * day has moved on since it was seen, or the device's day is already past
 * it (a device clock a little fast asked just before the server's midnight,
 * so the next call asks again rather than keep yesterday for the session).
 */
export function cachedServerToday(now: Date = new Date()): string | null {
  const today = deviceGameDay(now)
  if (!known || !known.seenOn || known.seenOn !== today) return null
  if (today && today > known.date) return null
  return known.date
}

/**
 * The server's today: remembered, or asked for (one request at a time).
 * Resolves to null if the request fails, so callers keep their fallback;
 * a failure isn't remembered and the next call asks again.
 */
export function fetchServerToday(
  load: () => Promise<string | null> = gameService.getGameDate
): Promise<string | null> {
  const hit = cachedServerToday()
  if (hit) return Promise.resolve(hit)
  if (!pending) {
    pending = load()
      .then((date) => {
        if (date) rememberServerToday(date)
        return date
      })
      .catch(() => null)
      .finally(() => {
        pending = null
      })
  }
  return pending
}

/** Tests only: forget everything. */
export function resetServerToday() {
  known = null
  pending = null
}

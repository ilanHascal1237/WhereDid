// The API's GAME_TZ default, used when the server doesn't say.
export const DEFAULT_GAME_TZ = 'America/New_York'

/**
 * Seconds until the next midnight in `timeZone` (the Daily reset time).
 * Uses Intl so it's right no matter what time zone the browser is in. Only
 * a fallback for an API that doesn't send `nextResetAt`; it is off by an
 * hour on daylight-saving change days.
 */
export function secondsToMidnight(now: Date = new Date(), timeZone = DEFAULT_GAME_TZ): number {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone,
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(now)
    const get = (type: string) => Number(parts.find((p) => p.type === type)?.value ?? 0)
    return 86400 - (get('hour') * 3600 + get('minute') * 60 + get('second'))
  } catch {
    return 0
  }
}

/**
 * Seconds left until the next Daily: until the server's `resetAt` instant
 * when given (never negative), else until midnight in `timeZone`.
 */
export function secondsUntilReset(
  resetAt: string | undefined,
  timeZone: string | undefined,
  now: Date = new Date()
): number {
  const target = resetAt ? Date.parse(resetAt) : NaN
  if (!Number.isNaN(target)) return Math.max(0, Math.ceil((target - now.getTime()) / 1000))
  return secondsToMidnight(now, timeZone || DEFAULT_GAME_TZ)
}

/** 3725 -> "01:02:05" */
export function formatHMS(totalSeconds: number): string {
  const s = Math.max(0, Math.floor(totalSeconds))
  return [Math.floor(s / 3600), Math.floor((s % 3600) / 60), s % 60]
    .map((n) => String(n).padStart(2, '0'))
    .join(':')
}

/** 3725 -> "1 hour, 2 minutes" for screen readers. */
export function describeDuration(totalSeconds: number): string {
  const h = Math.floor(totalSeconds / 3600)
  const m = Math.floor((totalSeconds % 3600) / 60)
  const parts = []
  if (h) parts.push(`${h} hour${h === 1 ? '' : 's'}`)
  if (m || !h) parts.push(`${m} minute${m === 1 ? '' : 's'}`)
  return parts.join(', ')
}

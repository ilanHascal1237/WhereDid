// "Top 15%" beside your streak and win rate in the Stats tab: how you stack up
// against today's Daily players.
//
// When a Daily ends, the browser adds four bucket indexes to its
// daily_finish event (current and longest streak, win rate, games played).
// Never the exact numbers: an exact streak, 47 today and 48 tomorrow, would
// let someone link a player across days, which the server's daily-rotating
// anonymous id exists to stop. GET /game/daily-stats sends back how many of
// today's finishers reported each bucket, and the percent is worked out here,
// so looking at it never sends your stats anywhere.
//
// The buckets come from players' browsers, so they can be inflated; the Stats
// tab says so. The lists must match backend/app/analytics/events.py.

import type { DailyStats } from './stats'

/** [low, high] inclusive; null means no upper bound. */
type Bucket = readonly [number, number | null]

export const STREAK_BUCKETS: readonly Bucket[] = [
  [0, 0], [1, 1], [2, 3], [4, 7], [8, 14], [15, 30], [31, 60], [61, null],
]
export const WIN_RATE_BUCKETS: readonly Bucket[] = [
  [0, 19], [20, 39], [40, 59], [60, 79], [80, 89], [90, 100],
]
export const PLAYED_BUCKETS: readonly Bucket[] = [
  [1, 1], [2, 4], [5, 9], [10, 29], [30, 99], [100, null],
]

/** The index of the bucket holding `value`, or null when none does. */
export function bucketIndex(value: number, buckets: readonly Bucket[]): number | null {
  if (!Number.isInteger(value)) return null
  const i = buckets.findIndex(([lo, hi]) => value >= lo && (hi === null || value <= hi))
  return i < 0 ? null : i
}

export interface SelfReportedBuckets {
  streakBucket: number
  longestStreakBucket: number
  winRateBucket: number
  playedBucket: number
}

/**
 * The buckets to send with daily_finish, from the stats saved after this
 * finish, or null when there's nothing to report (storage blocked, so no
 * games are saved).
 */
export function selfReportedBuckets(stats: DailyStats): SelfReportedBuckets | null {
  const streakBucket = bucketIndex(stats.current, STREAK_BUCKETS)
  const longestStreakBucket = bucketIndex(Math.max(stats.best, stats.current), STREAK_BUCKETS)
  const winRateBucket = bucketIndex(stats.winRate, WIN_RATE_BUCKETS)
  const playedBucket = bucketIndex(stats.played, PLAYED_BUCKETS)
  if (streakBucket === null || longestStreakBucket === null || winRateBucket === null || playedBucket === null) {
    return null
  }
  return { streakBucket, longestStreakBucket, winRateBucket, playedBucket }
}

export interface Standing {
  date: string
  /** Players whose browsers reported buckets today. */
  reported: number
  currentStreak: number[]
  longestStreak: number[]
  winRate: number[]
  played: number[]
}

const isCount = (n: unknown): n is number => typeof n === 'number' && Number.isInteger(n) && n >= 0
const isCounts = (v: unknown, length: number): v is number[] =>
  Array.isArray(v) && v.length === length && v.every(isCount)

/**
 * The `buckets` part of the daily-stats response, or null when there's
 * nothing to show (no reports yet, an older API, or not the
 * expected shape).
 */
export function parseStanding(data: unknown): Standing | null {
  if (!data || typeof data !== 'object') return null
  const { date, buckets } = data as Record<string, unknown>
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null
  if (!buckets || typeof buckets !== 'object') return null
  const b = buckets as Record<string, unknown>
  if (!isCount(b.reported) || b.reported <= 0) return null
  if (
    !isCounts(b.currentStreak, STREAK_BUCKETS.length) ||
    !isCounts(b.longestStreak, STREAK_BUCKETS.length) ||
    !isCounts(b.winRate, WIN_RATE_BUCKETS.length) ||
    !isCounts(b.played, PLAYED_BUCKETS.length)
  ) {
    return null
  }
  return {
    date,
    reported: b.reported,
    currentStreak: b.currentStreak,
    longestStreak: b.longestStreak,
    winRate: b.winRate,
    played: b.played,
  }
}

/**
 * "Top X%": the share of today's reporters in your bucket or a higher one,
 * rounded up, so you're never shown as better than you are. Buckets hide
 * where you sit inside yours, so everyone in it counts as level with you.
 * Your own report may not be counted yet (the server's counts are up to a
 * minute old): when your bucket is empty, you're added to it.
 */
export function topPercent(counts: number[], index: number | null): number | null {
  if (index === null || index < 0 || index >= counts.length) return null
  const reported = counts.reduce((a, b) => a + b, 0)
  if (reported <= 0) return null
  const you = counts[index] === 0 ? 1 : 0
  const atOrAbove = counts.slice(index).reduce((a, b) => a + b, 0) + you
  return Math.ceil((atOrAbove * 100) / (reported + you))
}

// Above this, "Top 80%" reads as a put-down rather than news, so no note.
export const MAX_SHOWN_TOP_PERCENT = 50

export interface StandingNotes {
  current: string | null
  best: string | null
  winRate: string | null
}

const note = (pct: number | null) => (pct !== null && pct <= MAX_SHOWN_TOP_PERCENT ? `Top ${pct}%` : null)

/**
 * The notes beside current streak, longest streak and win rate, each null
 * when there's nothing worth showing. Only once the player has finished the
 * standing's day (`finishedThatDay`), like the solve rate, and a streak of 0
 * gets no note.
 */
export function standingNotes(stats: DailyStats, standing: Standing | null, finishedThatDay: boolean): StandingNotes {
  const none = { current: null, best: null, winRate: null }
  if (!standing || !finishedThatDay || stats.played <= 0) return none
  return {
    current: stats.current > 0 ? note(topPercent(standing.currentStreak, bucketIndex(stats.current, STREAK_BUCKETS))) : null,
    best: stats.best > 0 ? note(topPercent(standing.longestStreak, bucketIndex(stats.best, STREAK_BUCKETS))) : null,
    winRate: note(topPercent(standing.winRate, bucketIndex(stats.winRate, WIN_RATE_BUCKETS))),
  }
}

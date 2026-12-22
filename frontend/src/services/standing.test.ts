import { describe, expect, it } from 'vitest'
import {
  bucketIndex,
  MAX_SHOWN_TOP_PERCENT,
  parseStanding,
  PLAYED_BUCKETS,
  selfReportedBuckets,
  standingNotes,
  STREAK_BUCKETS,
  topPercent,
  WIN_RATE_BUCKETS,
} from './standing'
import type { DailyStats } from './stats'

const stats = (over: Partial<DailyStats> = {}): DailyStats => ({
  played: 40,
  won: 33,
  winRate: 82,
  current: 9,
  best: 21,
  distribution: [0, 0, 0, 0, 0, 0],
  recent: [],
  ...over,
})

const API = {
  date: '2026-12-21',
  players: 300,
  buckets: {
    reported: 200,
    currentStreak: [40, 40, 30, 30, 30, 20, 8, 2],
    longestStreak: [10, 20, 30, 40, 50, 30, 15, 5],
    winRate: [10, 20, 30, 40, 60, 40],
    played: [10, 30, 40, 60, 50, 10],
  },
}

describe('bucket lists', () => {
  it.each([
    ['streak', STREAK_BUCKETS, 0],
    ['win rate', WIN_RATE_BUCKETS, 0],
    ['played', PLAYED_BUCKETS, 1],
  ] as const)('%s buckets are contiguous from %#', (_name, buckets, lo) => {
    expect(buckets[0][0]).toBe(lo)
    for (let i = 1; i < buckets.length; i++) expect(buckets[i][0]).toBe((buckets[i - 1][1] as number) + 1)
  })

  it('match the backend (events.py)', () => {
    expect(STREAK_BUCKETS).toEqual([[0, 0], [1, 1], [2, 3], [4, 7], [8, 14], [15, 30], [31, 60], [61, null]])
    expect(WIN_RATE_BUCKETS).toEqual([[0, 19], [20, 39], [40, 59], [60, 79], [80, 89], [90, 100]])
    expect(PLAYED_BUCKETS).toEqual([[1, 1], [2, 4], [5, 9], [10, 29], [30, 99], [100, null]])
  })
})

describe('bucketIndex', () => {
  it.each([
    [0, 0], [1, 1], [2, 2], [3, 2], [4, 3], [7, 3], [8, 4], [14, 4], [15, 5], [30, 5], [31, 6], [60, 6],
    [61, 7], [5000, 7],
  ])('streak %i is bucket %i', (value, index) => {
    expect(bucketIndex(value, STREAK_BUCKETS)).toBe(index)
  })

  it.each([[0, 0], [19, 0], [20, 1], [79, 3], [80, 4], [89, 4], [90, 5], [100, 5]])(
    'win rate %i%% is bucket %i',
    (value, index) => {
      expect(bucketIndex(value, WIN_RATE_BUCKETS)).toBe(index)
    }
  )

  it('is null outside every bucket or for a non-integer', () => {
    expect(bucketIndex(0, PLAYED_BUCKETS)).toBeNull()
    expect(bucketIndex(-1, STREAK_BUCKETS)).toBeNull()
    expect(bucketIndex(101, WIN_RATE_BUCKETS)).toBeNull()
    expect(bucketIndex(2.5, STREAK_BUCKETS)).toBeNull()
    expect(bucketIndex(NaN, STREAK_BUCKETS)).toBeNull()
  })
})

describe('selfReportedBuckets', () => {
  it('sends bucket indexes, never the exact numbers', () => {
    expect(selfReportedBuckets(stats())).toEqual({
      streakBucket: 4,
      longestStreakBucket: 5,
      winRateBucket: 4,
      playedBucket: 4,
    })
  })

  it('a first game lost', () => {
    expect(selfReportedBuckets(stats({ played: 1, won: 0, winRate: 0, current: 0, best: 0 }))).toEqual({
      streakBucket: 0,
      longestStreakBucket: 0,
      winRateBucket: 0,
      playedBucket: 0,
    })
  })

  it('never reports a longest streak below the current one', () => {
    const b = selfReportedBuckets(stats({ current: 9, best: 3 }))!
    expect(b.longestStreakBucket).toBeGreaterThanOrEqual(b.streakBucket)
  })

  it('sends nothing when no games are saved (storage blocked)', () => {
    expect(selfReportedBuckets(stats({ played: 0, won: 0, winRate: 0, current: 0, best: 0 }))).toBeNull()
  })
})

describe('parseStanding', () => {
  it('accepts the API shape', () => {
    expect(parseStanding(API)).toEqual({ date: '2026-12-21', ...API.buckets })
  })

  it.each([
    null,
    'nope',
    {},
    { ...API, buckets: null }, // nobody has reported yet
    { date: API.date, players: 300 }, // an older API
    { ...API, date: '21/12/2026' },
    { ...API, buckets: { ...API.buckets, reported: 0 } },
    { ...API, buckets: { ...API.buckets, reported: '200' } },
    { ...API, buckets: { ...API.buckets, winRate: [1, 2, 3] } },
    { ...API, buckets: { ...API.buckets, currentStreak: [1, 1, 1, 1, 1, 1, 1, -1] } },
    { ...API, buckets: { ...API.buckets, played: 'lots' } },
  ])('is null for %j', (data) => {
    expect(parseStanding(data)).toBeNull()
  })
})

describe('topPercent', () => {
  it('counts your bucket and every higher one', () => {
    expect(topPercent([50, 30, 15, 5], 3)).toBe(5)
    expect(topPercent([50, 30, 15, 5], 2)).toBe(20)
    expect(topPercent([50, 30, 15, 5], 0)).toBe(100)
  })

  it('rounds up, so you never look better than you are', () => {
    expect(topPercent([2, 1], 1)).toBe(34)
  })

  it('adds you when your own report is not counted yet', () => {
    expect(topPercent([1000, 0], 1)).toBe(1)
    expect(topPercent([1, 0], 1)).toBe(50) // two players, not "Top 1%"
  })

  it('is 100% (so no note shows) when you are the only one', () => {
    expect(topPercent([0, 1, 0], 1)).toBe(100)
  })

  it('is null with no reports or no bucket', () => {
    expect(topPercent([0, 0, 0], 1)).toBeNull()
    expect(topPercent([1, 2], null)).toBeNull()
    expect(topPercent([1, 2], 5)).toBeNull()
  })
})

describe('standingNotes', () => {
  const standing = parseStanding(API)

  it('shows Top X% beside streak, best streak and win rate', () => {
    // streak 9 -> bucket 4: 30+20+8+2 = 60 of 200 = 30%
    // best 21 -> bucket 5: 30+15+5 = 50 of 200 = 25%
    // win rate 82% -> bucket 4: 60+40 = 100 of 200 = 50%
    expect(standingNotes(stats(), standing, true)).toEqual({
      current: 'Top 30%',
      best: 'Top 25%',
      winRate: 'Top 50%',
    })
  })

  it(`leaves out anything worse than the top ${MAX_SHOWN_TOP_PERCENT}%`, () => {
    const notes = standingNotes(stats({ current: 1, best: 2, winRate: 60 }), standing, true)
    expect(notes).toEqual({ current: null, best: null, winRate: null })
  })

  it('gives a streak of 0 no note', () => {
    expect(standingNotes(stats({ current: 0 }), standing, true).current).toBeNull()
  })

  it('shows nothing until you have finished that day', () => {
    expect(standingNotes(stats(), standing, false)).toEqual({ current: null, best: null, winRate: null })
  })

  it('shows nothing without a standing or any games', () => {
    expect(standingNotes(stats(), null, true)).toEqual({ current: null, best: null, winRate: null })
    expect(standingNotes(stats({ played: 0 }), standing, true)).toEqual({ current: null, best: null, winRate: null })
  })
})

import { describe, expect, it } from 'vitest'
import {
  describeStanding,
  distributionRows,
  formatCommunityStats,
  parseCommunityStats,
  parseDistribution,
  parseSolvedIn,
  percentOf,
  withOwnResult,
} from './communityStats'

const API = { date: '2026-12-18', players: 1204, finished: 1010, solved: 626, solvedRate: 62 }

describe('parseCommunityStats', () => {
  it('accepts the API shape', () => {
    expect(parseCommunityStats(API)).toEqual({ date: '2026-12-18', players: 1204, finished: 1010, solvedRate: 62 })
  })

  it('keeps a null rate (nobody has finished yet)', () => {
    expect(parseCommunityStats({ ...API, finished: 0, solved: 0, solvedRate: null })).toEqual({
      date: '2026-12-18',
      players: 1204,
      finished: 0,
      solvedRate: null,
    })
  })

  it('keeps a small count without a rate', () => {
    expect(
      parseCommunityStats({ date: '2026-12-18', players: 3, finished: null, solved: null, solvedRate: null })
    ).toEqual({ date: '2026-12-18', players: 3, finished: null, solvedRate: null })
  })

  it('is null before anyone has played', () => {
    expect(parseCommunityStats({ ...API, players: 0, finished: 0, solved: 0, solvedRate: null })).toBeNull()
  })

  it.each([
    null,
    undefined,
    'nope',
    {},
    { ...API, players: '3' },
    { ...API, players: 0 },
    { ...API, players: 1.5 },
    { ...API, solvedRate: -1 },
    { ...API, solvedRate: 101 },
    { ...API, solvedRate: 62.5 },
    { ...API, solvedRate: undefined },
    { ...API, date: '12/18/2026' },
    { players: 3, solvedRate: 10 },
    // The old response (solved ÷ players, no minimum) isn't shown.
    { date: '2026-12-18', players: 3, solved: 1 },
  ])('rejects %j', (data) => {
    expect(parseCommunityStats(data)).toBeNull()
  })
})

describe('formatCommunityStats', () => {
  const stats = { date: '2026-12-18', players: 1204, finished: 1010, solvedRate: 62 }

  it('shows who opened, who finished and the rate once the player has played', () => {
    expect(formatCommunityStats(stats, true)).toBe('1,204 opened · 1,010 finished · 62% solved')
  })

  it('hides the rate while the player is still playing', () => {
    expect(formatCommunityStats(stats, false)).toBe('1,204 players today')
  })

  it('shows only the count when nobody has finished yet', () => {
    expect(formatCommunityStats({ ...stats, solvedRate: null }, true)).toBe('1,204 players today')
  })

  it('shows a 0% day as is', () => {
    expect(formatCommunityStats({ ...stats, solvedRate: 0 }, true)).toBe('1,204 opened · 1,010 finished · 0% solved')
  })

  it('shows one player without a rate', () => {
    expect(formatCommunityStats({ date: '2026-12-18', players: 1, finished: 0, solvedRate: null }, true)).toBe('1 player today')
  })

  it('leaves the rate out when it is unclear how many it covers', () => {
    expect(formatCommunityStats({ ...stats, finished: null }, true)).toBe('1,204 players today')
  })

  it('reads fine for one player', () => {
    expect(formatCommunityStats({ date: '2026-12-18', players: 1, finished: 1, solvedRate: 100 }, true)).toBe(
      '1 opened · 1 finished · 100% solved'
    )
  })

  it('shows nothing without data', () => {
    expect(formatCommunityStats(null, true)).toBeNull()
    expect(formatCommunityStats(null, false)).toBeNull()
  })
})

const DIST = { finished: 612, solvedIn: [88, 190, 121, 47], missed: 166 }

describe('parseSolvedIn', () => {
  it('keeps the day\'s results', () => {
    expect(parseSolvedIn({ ...API, results: DIST })).toEqual({ date: '2026-12-18', results: DIST })
  })

  it('is null results before anyone finishes', () => {
    expect(parseSolvedIn({ ...API, results: null })).toEqual({ date: '2026-12-18', results: null })
  })

  it('is there even when the players line is hidden', () => {
    const data = { date: '2026-12-18', players: null, finished: null, solved: null, solvedRate: null, results: DIST }
    expect(parseCommunityStats(data)).toBeNull()
    expect(parseSolvedIn(data)?.results).toEqual(DIST)
  })

  it('is null for an older API or a bad date', () => {
    expect(parseSolvedIn(API)).toBeNull()
    expect(parseSolvedIn({ ...API, date: '12/18/2026', results: DIST })).toBeNull()
    expect(parseSolvedIn(null)).toBeNull()
  })

  it.each([
    'x',
    { ...DIST, finished: 0, solvedIn: [0, 0, 0, 0], missed: 0 },
    { ...DIST, finished: 611 }, // the counts don't add up
    { ...DIST, solvedIn: [] },
    { ...DIST, solvedIn: [88, -1, 121, 47] },
    { ...DIST, solvedIn: [88, 190.5, 121, 47] },
    { ...DIST, solvedIn: 'many' },
    { ...DIST, missed: null },
  ])('drops bad results %j', (results) => {
    expect(parseDistribution(results)).toBeNull()
    expect(parseSolvedIn({ ...API, results })?.results).toBeNull()
  })
})

describe('percentOf', () => {
  it('rounds half up', () => {
    expect(percentOf(1, 8)).toBe(13) // 12.5
    expect(percentOf(190, 612)).toBe(31)
  })

  it('never shows 0 for some or 100 for not all', () => {
    expect(percentOf(1, 1000)).toBe(1)
    expect(percentOf(999, 1000)).toBe(99)
    expect(percentOf(0, 10)).toBe(0)
    expect(percentOf(10, 10)).toBe(100)
  })
})

describe('describeStanding', () => {
  const title = (...args: Parameters<typeof describeStanding>) => describeStanding(...args)?.title
  const detail = (...args: Parameters<typeof describeStanding>) => describeStanding(...args)?.detail

  it('counts the finishers who did strictly worse', () => {
    // Solved in 2: worse is 121 + 47 in 3 or 4, plus 166 misses = 334 of 612.
    expect(describeStanding(DIST, true, 2)).toEqual({
      title: 'You beat 54% of players',
      detail: '612 players have finished today',
    })
  })

  it('says it for the best result too', () => {
    expect(title(DIST, true, 1)).toBe('You beat 85% of players')
  })

  it('does not count ties as beaten', () => {
    expect(title({ finished: 10, solvedIn: [2, 6, 0, 0], missed: 2 }, true, 2)).toBe('You beat 20% of players')
  })

  it('rounds down, and never to 0 or 100', () => {
    expect(title({ finished: 1000, solvedIn: [990, 9, 1], missed: 0 }, true, 2)).toBe('You beat 1% of players')
    // 998 of 1,000 did worse: 99.8% is shown as 99%.
    expect(describeStanding({ finished: 1000, solvedIn: [1, 1, 998], missed: 0 }, true, 2)).toEqual({
      title: 'You beat 99% of players',
      detail: '1,000 players have finished today',
    })
  })

  it('never says 0% when solved but nobody did worse', () => {
    expect(describeStanding({ finished: 9, solvedIn: [8, 0, 0, 1], missed: 0 }, true, 4)).toEqual({
      title: 'Everyone solved it today',
      detail: '8 of 9 players got it in 1 guess',
    })
  })

  it('names the commonest result, the fewest guesses on a tie', () => {
    expect(detail({ finished: 9, solvedIn: [2, 6, 0, 1], missed: 0 }, true, 4)).toBe(
      '6 of 9 players got it in 2 guesses'
    )
    expect(detail({ finished: 5, solvedIn: [0, 2, 2, 1], missed: 0 }, true, 4)).toBe(
      '2 of 5 players got it in 2 guesses'
    )
  })

  it('reads right when everyone tied', () => {
    expect(detail({ finished: 9, solvedIn: [9], missed: 0 }, true, 1)).toBe('All 9 players got it in 1 guess')
    expect(detail({ finished: 2, solvedIn: [0, 2], missed: 0 }, true, 2)).toBe('Both players got it in 2 guesses')
  })

  it('says how many others missed after a miss', () => {
    expect(describeStanding(DIST, false, 4)).toEqual({
      title: "You're not the only one",
      detail: '166 of 612 players missed it today',
    })
  })

  it('does not say "not the only one" to the only one', () => {
    expect(describeStanding({ finished: 9, solvedIn: [5, 3], missed: 1 }, false, 4)).toEqual({
      title: 'You missed this one',
      detail: '8 of 9 players solved it today',
    })
  })

  it('says so when nobody else has finished, instead of comparing you with yourself', () => {
    const first = { title: "You're the first to finish", detail: 'Come back later to see how others did' }
    expect(describeStanding({ finished: 1, solvedIn: [0, 1], missed: 0 }, true, 2)).toEqual(first)
    expect(describeStanding({ finished: 1, solvedIn: [0, 0, 0, 0], missed: 1 }, false, 4)).toEqual(first)
  })

  it('is null for a result that does not fit', () => {
    expect(describeStanding(DIST, true, 5)).toBeNull()
    expect(describeStanding(DIST, true, 0)).toBeNull()
  })
})

describe('withOwnResult', () => {
  it('starts the day when nobody is counted yet', () => {
    expect(withOwnResult(null, true, 2)).toEqual({ finished: 1, solvedIn: [0, 1], missed: 0 })
    expect(withOwnResult(null, false, 4)).toEqual({ finished: 1, solvedIn: [0, 0, 0, 0], missed: 1 })
  })

  it('adds a result the counts miss', () => {
    const one = { finished: 1, solvedIn: [1], missed: 0 }
    expect(withOwnResult(one, true, 3)).toEqual({ finished: 2, solvedIn: [1, 0, 1], missed: 0 })
    expect(withOwnResult(one, false, 4)).toEqual({ finished: 2, solvedIn: [1, 0, 0, 0], missed: 1 })
    expect(one.solvedIn).toEqual([1])
  })

  it('adds you beside someone with the same result when the counts have not moved since you were playing', () => {
    const other = { finished: 1, solvedIn: [0, 1], missed: 0 }
    const both = withOwnResult(other, true, 2, other)
    expect(both).toEqual({ finished: 2, solvedIn: [0, 2], missed: 0 })
    const missed = { finished: 1, solvedIn: [0, 0, 0, 0], missed: 1 }
    expect(withOwnResult(missed, false, 4, missed)).toEqual({ ...missed, finished: 2, missed: 2 })
  })

  it('does not count you twice once the counts include you', () => {
    const before = { finished: 1, solvedIn: [0, 1], missed: 0 }
    const after = { finished: 2, solvedIn: [0, 2], missed: 0 }
    expect(withOwnResult(after, true, 2, before)).toBe(after)
    const first = { finished: 1, solvedIn: [1], missed: 0 }
    expect(withOwnResult(first, true, 1, null)).toBe(first)
  })

  it('leaves the counts alone when the result can already be in them', () => {
    expect(withOwnResult(DIST, true, 2)).toBe(DIST)
    expect(withOwnResult(DIST, false, 4)).toBe(DIST)
  })
})

describe('distributionRows', () => {
  it('has one row per guess count plus Missed, with your row marked', () => {
    expect(distributionRows(DIST, true, 2, 4)).toEqual([
      { label: '1 guess', percent: 14, isYou: false, description: '1 guess: 14% of players' },
      { label: '2 guesses', percent: 31, isYou: true, description: '2 guesses: 31% of players, including you' },
      { label: '3 guesses', percent: 20, isYou: false, description: '3 guesses: 20% of players' },
      { label: '4 guesses', percent: 8, isYou: false, description: '4 guesses: 8% of players' },
      { label: 'Missed', percent: 27, isYou: false, description: 'Missed: 27% of players' },
    ])
  })

  it('marks Missed after a loss', () => {
    const rows = distributionRows(DIST, false, 4, 4)
    expect(rows.filter((r) => r.isYou).map((r) => r.label)).toEqual(['Missed'])
  })

  it('pads to the board\'s guesses when nobody reached them yet', () => {
    const rows = distributionRows({ finished: 10, solvedIn: [4, 6], missed: 0 }, true, 1, 4)
    expect(rows.map((r) => r.label)).toEqual(['1 guess', '2 guesses', '3 guesses', '4 guesses', 'Missed'])
    expect(rows[3].percent).toBe(0)
  })

  it('keeps a longer count someone reached on an older round', () => {
    const rows = distributionRows({ finished: 10, solvedIn: [4, 5, 0, 0, 0, 1], missed: 0 }, true, 1, 4)
    expect(rows.map((r) => r.label)).toEqual([
      '1 guess', '2 guesses', '3 guesses', '4 guesses', '5 guesses', '6 guesses', 'Missed',
    ])
  })
})

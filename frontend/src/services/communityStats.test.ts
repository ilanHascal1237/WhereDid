import { describe, expect, it } from 'vitest'
import { formatCommunityStats, parseCommunityStats } from './communityStats'

const API = { date: '2026-12-18', players: 1204, finished: 1010, solved: 626, solvedRate: 62 }

describe('parseCommunityStats', () => {
  it('accepts the API shape', () => {
    expect(parseCommunityStats(API)).toEqual({ date: '2026-12-18', players: 1204, solvedRate: 62 })
  })

  it('keeps a null rate (nobody has finished yet)', () => {
    expect(parseCommunityStats({ ...API, finished: 0, solved: 0, solvedRate: null })).toEqual({
      date: '2026-12-18',
      players: 1204,
      solvedRate: null,
    })
  })

  it('keeps a small count, which comes without a rate below the server minimum', () => {
    expect(
      parseCommunityStats({ date: '2026-12-18', players: 3, finished: null, solved: null, solvedRate: null })
    ).toEqual({ date: '2026-12-18', players: 3, solvedRate: null })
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
  const stats = { date: '2026-12-18', players: 1204, solvedRate: 62 }

  it('shows the count and the rate once the player has played', () => {
    expect(formatCommunityStats(stats, true)).toBe('1,204 players today · 62% solved')
  })

  it('hides the rate while the player is still playing', () => {
    expect(formatCommunityStats(stats, false)).toBe('1,204 players today')
  })

  it('shows only the count when nobody has finished yet', () => {
    expect(formatCommunityStats({ ...stats, solvedRate: null }, true)).toBe('1,204 players today')
  })

  it('shows a 0% day as is', () => {
    expect(formatCommunityStats({ ...stats, solvedRate: 0 }, true)).toBe('1,204 players today · 0% solved')
  })

  it('shows one player without a rate', () => {
    expect(formatCommunityStats({ date: '2026-12-18', players: 1, solvedRate: null }, true)).toBe('1 player today')
  })

  it('uses the singular with a rate too (if the server minimum is lowered)', () => {
    expect(formatCommunityStats({ date: '2026-12-18', players: 1, solvedRate: 100 }, true)).toBe(
      '1 player today · 100% solved'
    )
  })

  it('shows nothing without data', () => {
    expect(formatCommunityStats(null, true)).toBeNull()
    expect(formatCommunityStats(null, false)).toBeNull()
  })
})

import { describe, expect, it } from 'vitest'
import { formatCommunityStats, parseCommunityStats, solvedPercent } from './communityStats'

describe('parseCommunityStats', () => {
  it('accepts the API shape', () => {
    expect(parseCommunityStats({ date: '2026-12-18', players: 1204, solved: 746 })).toEqual({
      date: '2026-12-18',
      players: 1204,
      solved: 746,
    })
  })

  it('caps solved at players', () => {
    expect(parseCommunityStats({ date: '2026-12-18', players: 2, solved: 5 })?.solved).toBe(2)
  })

  it.each([
    null,
    undefined,
    'nope',
    {},
    { date: '2026-12-18', players: '3', solved: 1 },
    { date: '2026-12-18', players: 3, solved: -1 },
    { date: '2026-12-18', players: 1.5, solved: 1 },
    { date: '12/18/2026', players: 3, solved: 1 },
    { players: 3, solved: 1 },
  ])('rejects %j', (data) => {
    expect(parseCommunityStats(data)).toBeNull()
  })
})

describe('solvedPercent', () => {
  it('rounds to a whole percent', () => {
    expect(solvedPercent({ players: 1204, solved: 746 })).toBe(62)
    expect(solvedPercent({ players: 3, solved: 2 })).toBe(67)
  })

  it('is 0 with no players', () => {
    expect(solvedPercent({ players: 0, solved: 0 })).toBe(0)
  })

  it("never rounds a solver down to 0% or a miss up to 100%", () => {
    expect(solvedPercent({ players: 1000, solved: 1 })).toBe(1)
    expect(solvedPercent({ players: 1000, solved: 999 })).toBe(99)
    expect(solvedPercent({ players: 4, solved: 4 })).toBe(100)
    expect(solvedPercent({ players: 4, solved: 0 })).toBe(0)
  })
})

describe('formatCommunityStats', () => {
  it('formats the backlog example', () => {
    expect(formatCommunityStats({ date: '2026-12-18', players: 1204, solved: 746 })).toBe(
      '1,204 players today · 62% solved'
    )
  })

  it('uses the singular for one player', () => {
    expect(formatCommunityStats({ date: '2026-12-18', players: 1, solved: 0 })).toBe(
      '1 player today · 0% solved'
    )
  })

  it('shows nothing before anyone has played or without data', () => {
    expect(formatCommunityStats({ date: '2026-12-18', players: 0, solved: 0 })).toBeNull()
    expect(formatCommunityStats(null)).toBeNull()
  })
})

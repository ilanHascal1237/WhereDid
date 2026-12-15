import { describe, expect, it } from 'vitest'
import { roundStatus } from './daily'

describe('roundStatus', () => {
  it("trusts the server's outcome", () => {
    expect(roundStatus({ correct: false, outcome: 'playing' }, 4, 4)).toBe('playing')
    expect(roundStatus({ correct: false, outcome: 'lost' }, 1, 4)).toBe('lost')
    expect(roundStatus({ correct: true, outcome: 'won' }, 1, 4)).toBe('won')
  })

  it('falls back to the guess count without one (older backend)', () => {
    expect(roundStatus({ correct: true }, 2, 4)).toBe('won')
    expect(roundStatus({ correct: false }, 3, 4)).toBe('playing')
    expect(roundStatus({ correct: false }, 4, 4)).toBe('lost')
  })
})

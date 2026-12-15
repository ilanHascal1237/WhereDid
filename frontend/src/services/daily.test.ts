import { describe, expect, it } from 'vitest'
import { GameState } from '../types'
import { hintsRevealedOf, restoreSavedGame, roundStatus } from './daily'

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

describe('restoreSavedGame', () => {
  // Shape of a Daily save from before hidden hints (and before `date`).
  const oldSave = {
    currentPlayer: { id: 'p1', name: 'Stephen Curry' },
    difficulty: 'easy',
    guesses: ['Duke'],
    maxGuesses: 6,
    gameStatus: 'playing',
    hints: ['Colors: red and black', 'Conference: Atlantic 10', 'Mascot: Wildcats'],
  } as unknown as GameState

  it('loads a save without hintsRevealed with no hints shown', () => {
    const restored = restoreSavedGame(oldSave, '2026-12-15')
    expect(restored.hintsRevealed).toBe(0)
    expect(restored.guesses).toEqual(['Duke'])
  })

  it('falls back to the storage key date when the save has none', () => {
    expect(restoreSavedGame(oldSave, '2026-12-15').date).toBe('2026-12-15')
    expect(restoreSavedGame({ ...oldSave, date: '2026-12-14' }, '2026-12-15').date).toBe(
      '2026-12-14'
    )
  })

  it('keeps a saved count, clamped to the hints the round has', () => {
    expect(restoreSavedGame({ ...oldSave, hintsRevealed: 2 }, null).hintsRevealed).toBe(2)
    expect(restoreSavedGame({ ...oldSave, hintsRevealed: 9 }, null).hintsRevealed).toBe(3)
    expect(restoreSavedGame({ ...oldSave, hintsRevealed: -1 }, null).hintsRevealed).toBe(0)
  })
})

describe('hintsRevealedOf', () => {
  it('treats a missing or bad value as 0', () => {
    expect(hintsRevealedOf({ hints: ['a', 'b'] })).toBe(0)
    expect(hintsRevealedOf({ hints: ['a', 'b'], hintsRevealed: Number.NaN })).toBe(0)
    expect(hintsRevealedOf({ hints: [], hintsRevealed: 2 })).toBe(0)
  })
})

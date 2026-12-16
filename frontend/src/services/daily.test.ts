import { describe, expect, it } from 'vitest'
import { GameState } from '../types'
import { hintsRevealedOf, mustResume, restoreSavedGame } from './daily'

describe('mustResume', () => {
  const save = {
    currentPlayer: { id: 'p1', name: 'Stephen Curry' },
    difficulty: 'medium',
    guesses: ['Duke'],
    maxGuesses: 4,
    gameStatus: 'playing',
    hints: [],
    date: '2026-12-15',
    roundToken: 'tok',
  } as unknown as GameState

  it('resumes a started game that has its round token', () => {
    expect(mustResume(save)).toBe(true)
  })

  it('resumes a finished game, token or not', () => {
    expect(mustResume({ ...save, gameStatus: 'lost', roundToken: null })).toBe(true)
    expect(mustResume({ ...save, gameStatus: 'won', roundToken: undefined })).toBe(true)
  })

  it('replaces an unfinished save without a token (from before round tokens)', () => {
    expect(mustResume({ ...save, roundToken: undefined })).toBe(false)
    expect(mustResume({ ...save, roundToken: null })).toBe(false)
  })

  it('does not lock an untouched board or a missing save', () => {
    expect(mustResume({ ...save, guesses: [] })).toBe(false)
    expect(mustResume(null)).toBe(false)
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

import { GameState, GuessResult } from '../types'

/**
 * Daily game status after a guess. The server's `outcome` (sent with every
 * tokened guess) is the source of truth; without it (older backend) it is
 * derived from the guess count.
 */
export function roundStatus(
  result: Pick<GuessResult, 'correct' | 'outcome'>,
  guessesUsed: number,
  maxGuesses: number
): GameState['gameStatus'] {
  if (result.outcome) return result.outcome
  if (result.correct) return 'won'
  return guessesUsed >= maxGuesses ? 'lost' : 'playing'
}

/** Revealed-hint count, clamped to the hints the round actually has. */
export function hintsRevealedOf(state: Pick<GameState, 'hints' | 'hintsRevealed'>): number {
  const n = Math.floor(state.hintsRevealed ?? 0)
  return Math.min(Math.max(Number.isFinite(n) ? n : 0, 0), state.hints.length)
}

/**
 * Normalize a Daily game read back from localStorage. Older saves can lack
 * newer fields: `date` falls back to the key it was stored under, and
 * `hintsRevealed` to 0 (nothing shown until the player asks).
 */
export function restoreSavedGame(saved: GameState, fallbackDate: string | null): GameState {
  return {
    ...saved,
    date: saved.date || fallbackDate,
    hintsRevealed: hintsRevealedOf(saved),
  }
}

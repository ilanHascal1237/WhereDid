import { GameState } from '../types'

/**
 * What the API calls the Daily's one set of rules, for the calls that take a
 * difficulty. Everyone gets the same hints and guesses, so results compare.
 */
export const DAILY_DIFFICULTY = 'standard'

/**
 * Whether a saved Daily game must be resumed as-is rather than replaced by
 * a fresh board. A day is locked once a guess was made (so it can't be
 * replayed), but an unfinished save from before round tokens existed can't
 * be continued: the API rejects guesses without a token and no longer
 * issues one with guesses already spent. That save gets a fresh board,
 * the same as opening the game in another browser, so it never gains
 * guesses past the maximum or reveals the answer early.
 */
export function mustResume(s: GameState | null): s is GameState {
  if (!s || (s.guesses.length === 0 && s.gameStatus === 'playing')) return false
  return s.gameStatus !== 'playing' || !!s.roundToken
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

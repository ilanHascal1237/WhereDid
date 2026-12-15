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

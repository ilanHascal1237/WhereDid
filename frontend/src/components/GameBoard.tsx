import React from 'react'
import { GameState, GuessOutcome } from '../types'
import CollegeInput from './CollegeInput'
import PlayerCard from './PlayerCard'
import HintReveal from './HintReveal'
import { hintsRevealedOf } from '../services/daily'
import GuessList, { GuessEntry } from './GuessList'
import GuessSlots from './GuessSlots'
import './GameBoard.css'

interface GameBoardProps {
  gameState: GameState
  // Resolves false if the guess couldn't be submitted (keeps the typed text).
  onGuess: (guessedCollege: string) => Promise<boolean>
  // Shown under the input when the last submit failed.
  guessError?: string | null
  // Reveal one more hint (the page persists the count).
  onRevealHint: () => void
}

/**
 * Per-guess outcomes for a game, falling back for saves from before
 * `guessOutcomes` existed: every guess wrong except a final winning one.
 */
export function outcomesFor(state: GameState): GuessOutcome[] {
  return state.guesses.map((_, i) => {
    const saved = state.guessOutcomes?.[i]
    if (saved) return saved
    return state.gameStatus === 'won' && i === state.guesses.length - 1 ? 'correct' : 'wrong'
  })
}

/**
 * The Daily board: player, hints, previous guesses and the input. The
 * end-of-game ticket is rendered by the page, above this board.
 */
const GameBoard: React.FC<GameBoardProps> = ({ gameState, onGuess, guessError, onRevealHint }) => {
  const playing = gameState.gameStatus === 'playing'
  const outcomes = outcomesFor(gameState)
  const entries: GuessEntry[] = gameState.guesses.map((text, i) => ({ text, state: outcomes[i] }))
  const wrongCount = outcomes.filter((o) => o !== 'correct').length

  return (
    <div className="game-board">
      <PlayerCard player={gameState.currentPlayer} />

      <HintReveal
        hints={gameState.hints}
        revealed={hintsRevealedOf(gameState)}
        onReveal={onRevealHint}
        canReveal={playing}
      />

      <GuessList guesses={entries} label="Previous guesses" />

      {playing && (
        <>
          <GuessSlots
            max={gameState.maxGuesses}
            used={gameState.guesses.length}
            won={false}
          />
          <CollegeInput
            onSubmit={onGuess}
            previousGuesses={gameState.guesses}
            shakeKey={wrongCount}
          />
          {guessError && (
            <p className="inline-error" role="alert">
              {guessError}
            </p>
          )}
        </>
      )}
    </div>
  )
}

export default GameBoard

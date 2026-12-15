import React, { useId, useState } from 'react'
import { GameState, GuessOutcome } from '../types'
import CollegeInput from './CollegeInput'
import PlayerCard from './PlayerCard'
import HintList from './HintList'
import GuessList, { GuessEntry } from './GuessList'
import GuessSlots from './GuessSlots'
import './GameBoard.css'

interface GameBoardProps {
  gameState: GameState
  // Resolves false if the guess couldn't be submitted (keeps the typed text).
  onGuess: (guessedCollege: string) => Promise<boolean>
  // Shown under the input when the last submit failed.
  guessError?: string | null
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
const GameBoard: React.FC<GameBoardProps> = ({ gameState, onGuess, guessError }) => {
  // Hints hidden by default per game rules
  const [showHints, setShowHints] = useState(false)
  const hintsId = useId()
  const playing = gameState.gameStatus === 'playing'
  const outcomes = outcomesFor(gameState)
  const entries: GuessEntry[] = gameState.guesses.map((text, i) => ({ text, state: outcomes[i] }))
  const wrongCount = outcomes.filter((o) => o !== 'correct').length

  return (
    <div className="game-board">
      <PlayerCard player={gameState.currentPlayer} />

      <section className="hints-section" aria-labelledby={`${hintsId}-title`}>
        <div className="hints-header">
          <h2 id={`${hintsId}-title`}>
            Hints
            <span className="hint-count">{gameState.hints.length}</span>
          </h2>
          <button
            type="button"
            className="toggle-hints-button"
            onClick={() => setShowHints((s) => !s)}
            aria-expanded={showHints}
            aria-controls={hintsId}
          >
            {showHints ? 'Hide' : 'Show'}
          </button>
        </div>
        <div id={hintsId} hidden={!showHints}>
          {showHints && <HintList hints={gameState.hints} />}
        </div>
      </section>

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

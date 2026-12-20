import React, { useEffect, useRef, useState } from 'react'
import CollegeInput from './CollegeInput'
import HintList from './HintList'
import HintReveal from './HintReveal'
import StatusMessage from './StatusMessage'
import LoadingState from './LoadingState'
import ErrorState from './ErrorState'
import { loadBestScore, saveBestScore } from '../services/stats'
import { ApiErrorInfo, describeError } from '../services/errors'
import './GameBoard.css'
import { trackStreakEnd } from '../services/analytics' // analytics

export const STARTING_LIVES = 3

export interface StreakRound {
  id: string
  prompt: React.ReactNode
  hints: string[]
  // Signed round token from the API, sent with the guess
  token: string
}

export interface StreakResult {
  correct: boolean
  // e.g. "Stephen Curry went to Davidson"
  answer: React.ReactNode
  logo?: string
}

interface StreakGameProps {
  // Distinguishes best scores per mode + settings, e.g. "endless:NBA:easy"
  bestScoreKey: string
  // Difficulty / league pickers shown before a run starts
  settings: React.ReactNode
  // 'reveal': hints start hidden and the player reveals them one at a time
  // (Endless). 'always': they're part of the question and always shown
  // (Mascot's clues).
  hintMode?: 'reveal' | 'always'
  // Shown while a round loads, e.g. "Finding a player…"
  loadingLabel?: string
  fetchRound: (seenIds: string[]) => Promise<StreakRound>
  // guess is null when the user skips
  checkGuess: (round: StreakRound, guess: string | null) => Promise<StreakResult>
}

type Phase = 'idle' | 'loading' | 'playing' | 'feedback' | 'over'

/**
 * Rapid-fire loop shared by endless and mascot modes: one guess per round,
 * a correct guess scores a point, a miss or skip costs a life.
 */
const StreakGame: React.FC<StreakGameProps> = ({
  bestScoreKey,
  settings,
  hintMode = 'always',
  loadingLabel = 'Loading the next round…',
  fetchRound,
  checkGuess,
}) => {
  const [phase, setPhase] = useState<Phase>('idle')
  const [round, setRound] = useState<StreakRound | null>(null)
  const [result, setResult] = useState<StreakResult | null>(null)
  const [score, setScore] = useState(0)
  const [combo, setCombo] = useState(0)
  const [lives, setLives] = useState(STARTING_LIVES)
  const [seenIds, setSeenIds] = useState<string[]>([])
  const [error, setError] = useState<ApiErrorInfo | null>(null)
  const [guessError, setGuessError] = useState<string | null>(null)
  const [best, setBest] = useState(0)
  // Best score when this run started, to tell "new best" from "tied".
  const [bestAtStart, setBestAtStart] = useState(0)
  const [hintsRevealed, setHintsRevealed] = useState(0)
  const nextButton = useRef<HTMLButtonElement>(null)
  // Id of the latest round request. A response for an older one (settings
  // changed or Start pressed again while it was loading) is dropped, so a
  // round from stale settings can never start.
  const requestId = useRef(0)

  // Settings changed: show their best score and go back to the start screen
  useEffect(() => {
    requestId.current++
    setBest(loadBestScore(bestScoreKey))
    setPhase('idle')
    setError(null)
  }, [bestScoreKey])

  useEffect(() => {
    if (phase === 'feedback') nextButton.current?.focus()
  }, [phase])

  const loadRound = async (seen: string[]) => {
    const id = ++requestId.current
    try {
      setPhase('loading')
      setError(null)
      setGuessError(null)
      const next = await fetchRound(seen)
      if (id !== requestId.current) return
      setRound(next)
      setHintsRevealed(0)
      setSeenIds([...seen, next.id])
      setResult(null)
      setPhase('playing')
    } catch (err) {
      if (id !== requestId.current) return
      setError(describeError(err, 'Failed to load the next round.'))
      console.error(err)
    }
  }

  const start = () => {
    setScore(0)
    setCombo(0)
    setLives(STARTING_LIVES)
    setBestAtStart(best)
    loadRound([])
  }

  // One guess in flight at a time. Round tokens are stateless, so a second
  // tap on Skip (or Skip during a typed guess) would otherwise be judged too
  // and cost a second life.
  const guessPending = useRef(false)

  const handleGuess = async (guess: string | null): Promise<boolean> => {
    if (!round || phase !== 'playing' || guessPending.current) return false
    guessPending.current = true
    setGuessError(null)
    try {
      const res = await checkGuess(round, guess)
      setResult(res)
      if (res.correct) {
        const nextScore = score + 1
        setScore(nextScore)
        setCombo((c) => c + 1)
        if (nextScore > best) {
          setBest(nextScore)
          saveBestScore(bestScoreKey, nextScore)
        }
      } else {
        setCombo(0)
        setLives((l) => l - 1)
        if (lives <= 1) trackStreakEnd(bestScoreKey, score) // analytics
      }
      setPhase('feedback')
      return true
    } catch (err) {
      console.error('Error submitting guess:', err)
      setGuessError(`${describeError(err, "Couldn't check that guess.").message} Try again.`)
      return false
    } finally {
      guessPending.current = false
    }
  }

  const handleNext = () => {
    if (lives <= 0) setPhase('over')
    else loadRound(seenIds)
  }

  const livesLeft = Math.max(lives, 0)
  const scoreboard = (
    <div className="scoreboard">
      <span>
        Score{' '}
        <strong key={score} className={score > 0 ? 'bump' : undefined}>
          {score}
        </strong>
      </span>
      <span className="lives" role="img" aria-label={`${livesLeft} of ${STARTING_LIVES} lives left`}>
        {Array.from({ length: STARTING_LIVES }, (_, i) => (
          <i key={i} className={i < livesLeft ? undefined : 'lost'} />
        ))}
      </span>
      <span>
        Best <strong>{best}</strong>
      </span>
    </div>
  )

  if (error) {
    return (
      <div className="game-board">
        {phase !== 'idle' && scoreboard}
        <ErrorState error={error} onRetry={() => loadRound(seenIds)} />
      </div>
    )
  }

  if (phase === 'idle' || phase === 'over') {
    const newBest = phase === 'over' && score > 0 && score > bestAtStart
    return (
      <div className="game-board">
        {settings}
        {phase === 'over' && (
          <StatusMessage variant={newBest ? 'won' : 'lost'} title={newBest ? 'New best!' : 'Game over'}>
            <p>
              You scored <strong>{score}</strong>
              {newBest ? (
                <span className="new-best"> · previous best {bestAtStart}</span>
              ) : (
                ` · best ${best}`
              )}
            </p>
          </StatusMessage>
        )}
        <button type="button" className="start-button" onClick={start}>
          {phase === 'over' ? 'Play again' : 'Start'}
        </button>
        {phase === 'idle' && best > 0 && <p className="guesses-left">Best score: {best}</p>}
      </div>
    )
  }

  if (phase === 'loading' || !round) {
    return (
      <div className="game-board">
        {scoreboard}
        <LoadingState label={loadingLabel} />
      </div>
    )
  }

  return (
    <div className="game-board">
      {scoreboard}
      {combo >= 2 && phase === 'playing' && <p className="combo">{combo} in a row</p>}
      {round.prompt}

      {hintMode === 'reveal' ? (
        <HintReveal
          key={round.id}
          hints={round.hints}
          revealed={hintsRevealed}
          onReveal={() => setHintsRevealed((n) => Math.min(n + 1, round.hints.length))}
          canReveal={phase === 'playing'}
        />
      ) : (
        round.hints.length > 0 && (
          <section className="hints-section" aria-label="Hints">
            <HintList hints={round.hints} />
          </section>
        )
      )}

      {phase === 'feedback' && result && (
        <StatusMessage
          variant={result.correct ? 'won' : 'lost'}
          title={result.correct ? 'Correct!' : 'Not quite'}
          logo={result.logo}
          actions={
            <button type="button" ref={nextButton} onClick={handleNext}>
              {lives > 0 ? 'Next' : 'See results'}
            </button>
          }
        >
          <p>{result.answer}</p>
        </StatusMessage>
      )}

      {phase === 'playing' && (
        <>
          <CollegeInput
            onSubmit={handleGuess}
            extraAction={
              <button type="button" className="skip-button" onClick={() => handleGuess(null)}>
                Skip
              </button>
            }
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

export default StreakGame

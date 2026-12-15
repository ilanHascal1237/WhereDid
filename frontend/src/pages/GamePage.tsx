import React, { useCallback, useEffect, useState } from 'react'
import { gameService } from '../services/gameService'
import { Difficulty, GameState, GuessOutcome } from '../types'
import { roundStatus } from '../services/daily'
import GameBoard, { outcomesFor } from '../components/GameBoard'
import OptionPicker, { DIFFICULTY_OPTIONS } from '../components/OptionPicker'
import LoadingState from '../components/LoadingState'
import ErrorState from '../components/ErrorState'
import ResultTicket from '../components/ResultTicket'
import { loadJSON, recordDailyResult, saveJSON } from '../services/storage'
import { ApiErrorInfo, describeError } from '../services/errors'
import {
  computeDailyStats,
  currentStreak,
  dailyKey,
  formatShortDate,
  loadStreak,
  recordDailyWin,
  Streak,
} from '../services/stats'
import './GamePage.css'

type OtherMode = 'endless' | 'mascot'

interface GamePageProps {
  onSwitchMode: (mode: OtherMode) => void
}

// Browser-local "today", used only as a best-effort cache-hit check on
// mount so a returning user gets an instant resume with no network flash in
// the common case (client and server agree on the date). It is NOT the
// source of truth for persistence or streak logic — the backend's
// `date` field (returned with every daily-challenge response) is, since the
// server and client clocks can disagree across timezones/midnight.
const todayString = () => {
  const d = new Date()
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  return `${d.getFullYear()}-${mm}-${dd}`
}

// A saved day is "locked" once a guess was made: it must be resumed as-is,
// never replaced by a fresh board (which would allow a replay).
const isLocked = (s: GameState | null): s is GameState =>
  !!s && (s.guesses.length > 0 || s.gameStatus !== 'playing')

const DIFFICULTY_LABEL: Record<Difficulty, string> = {
  easy: 'Easy',
  medium: 'Medium',
  hard: 'Hard',
}

const GamePage: React.FC<GamePageProps> = ({ onSwitchMode }) => {
  // Read once on mount. Reads under the local-today key only hit when the
  // saved game was itself written under the server's canonical date for that
  // day, which is what happens whenever client and server agreed at save
  // time. A miss falls through to a normal fetch, which then re-keys
  // everything off the server's `date`.
  const [initial] = useState(() => {
    const today = todayString()
    return { today, saved: loadJSON<GameState | null>(dailyKey(today), null) }
  })
  const { today } = initial

  const [gameState, setGameState] = useState<GameState>(() =>
    initial.saved
      ? // Back-compat: entries saved before `date` was tracked don't have
        // it. They were (by construction) saved under the local-today key,
        // so that key is the best available stand-in for their canonical date.
        { ...initial.saved, date: initial.saved.date || today }
      : {
          currentPlayer: null,
          difficulty: loadJSON<Difficulty>('wheredid:difficulty', 'medium'),
          guesses: [],
          maxGuesses: 4,
          gameStatus: 'playing',
          hints: [],
          date: null,
        }
  )
  const [streak, setStreak] = useState<Streak>(loadStreak)
  const [loading, setLoading] = useState(!initial.saved)
  const [error, setError] = useState<ApiErrorInfo | null>(null)
  const [guessError, setGuessError] = useState<string | null>(null)
  const [justFinished, setJustFinished] = useState(false)
  const [revealError, setRevealError] = useState<string | null>(null)
  const [revealAttempt, setRevealAttempt] = useState(0)

  /**
   * Load today's challenge at the given difficulty. Difficulty changes the
   * number of hints and guesses but not the player.
   */
  const loadDailyChallenge = useCallback(async (difficulty: Difficulty) => {
    try {
      setLoading(true)
      setError(null)
      const challenge = await gameService.getTodaysChallenge(difficulty)
      // Already played this server-date (e.g. the local-date cache missed
      // because of a timezone mismatch, or the countdown fired before the
      // server rolled over)? Resume it instead of handing out a fresh board.
      const existing = loadJSON<GameState | null>(dailyKey(challenge.date), null)
      if (isLocked(existing)) {
        let roundToken = existing.roundToken
        if (existing.gameStatus === 'playing' && !roundToken && challenge.roundToken) {
          // Game started before round tokens existed: get one with the
          // guesses already spent, at the game's own difficulty.
          const resumed = await gameService.getTodaysChallenge(existing.difficulty, {
            used: existing.guesses.length,
          })
          if (resumed.date === challenge.date) roundToken = resumed.roundToken
        }
        setGameState({ ...existing, date: challenge.date, roundToken })
        return
      }
      const hints = await gameService.getHints(challenge.player.id, difficulty)
      setGameState((prev) => ({
        ...prev,
        currentPlayer: challenge.player,
        difficulty: challenge.difficulty,
        maxGuesses: challenge.maxGuesses,
        guesses: [],
        guessOutcomes: [],
        gameStatus: 'playing',
        hints,
        roundToken: challenge.roundToken ?? null,
        // Server's canonical date for this challenge — the source of truth
        // for the storage key and streak logic below, not the client's guess.
        date: challenge.date,
      }))
    } catch (err) {
      setError(describeError(err, "Failed to load today's challenge."))
      console.error(err)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    const saved = initial.saved
    if (!saved) loadDailyChallenge(loadJSON<Difficulty>('wheredid:difficulty', 'medium'))
    // A game in progress saved before round tokens existed needs one.
    else if (saved.gameStatus === 'playing' && !saved.roundToken) loadDailyChallenge(saved.difficulty)
  }, [initial, loadDailyChallenge])

  // Persist progress so a refresh doesn't reset today's game. Keyed by the
  // server's canonical date (gameState.date) rather than the browser's
  // local date, so a client/server timezone mismatch can't cause this to
  // read back under the wrong key later.
  useEffect(() => {
    if (gameState.currentPlayer) saveJSON(dailyKey(gameState.date || today), gameState)
  }, [gameState, today])

  // A finished game without the answer (older backend, or the reveal failed
  // and the page was reloaded): fetch only the answer. The guesses are
  // already committed, so a failure here never hands out another guess.
  const revealId =
    gameState.gameStatus !== 'playing' && gameState.currentPlayer && !gameState.currentPlayer.college
      ? gameState.currentPlayer.id
      : null
  const revealToken = gameState.roundToken
  useEffect(() => {
    if (!revealId) return
    let cancelled = false
    setRevealError(null)
    gameService
      .revealAnswer(revealId, revealToken)
      .then((answer) => {
        if (cancelled) return
        setGameState((prev) =>
          prev.currentPlayer?.id === revealId
            ? { ...prev, currentPlayer: { ...prev.currentPlayer, ...answer } }
            : prev
        )
      })
      .catch((err) => {
        if (cancelled) return
        console.error('Error revealing the answer:', err)
        setRevealError(describeError(err, "Couldn't load the answer.").message)
      })
    return () => {
      cancelled = true
    }
  }, [revealId, revealToken, revealAttempt])

  const handleDifficultyChange = (difficulty: Difficulty) => {
    saveJSON('wheredid:difficulty', difficulty)
    loadDailyChallenge(difficulty)
  }

  const finish = (state: GameState, won: boolean) => {
    // gameState.date is the server's canonical date for the challenge just
    // finished; today is only a fallback for the (shouldn't-happen) case it
    // ends before any challenge has ever been loaded.
    const date = state.date || today
    setJustFinished(true)
    recordDailyResult(date, {
      won,
      guesses: state.guesses.length,
      maxGuesses: state.maxGuesses,
      difficulty: state.difficulty,
    })
    if (won) setStreak(recordDailyWin(streak, date))
  }

  const handleGuess = async (guessedCollege: string): Promise<boolean> => {
    if (!gameState.currentPlayer || gameState.gameStatus !== 'playing') return false
    setGuessError(null)

    try {
      const result = await gameService.submitGuess(
        gameState.currentPlayer.id,
        guessedCollege,
        gameState.difficulty,
        gameState.roundToken
      )
      const outcome: GuessOutcome = result.correct ? 'correct' : result.close ? 'close' : 'wrong'
      const guesses = [...gameState.guesses, guessedCollege]
      const guessOutcomes = [...outcomesFor(gameState), outcome]
      const status = roundStatus(result, guesses.length, gameState.maxGuesses)

      const next: GameState = {
        ...gameState,
        // Includes the college once the round is over (or on a correct guess)
        currentPlayer: result.player || gameState.currentPlayer,
        guesses,
        guessOutcomes,
        gameStatus: status,
        roundToken: result.roundToken ?? gameState.roundToken,
      }
      // Commit the guess before anything else; if the answer is missing
      // (older backend) the effect below fetches it separately.
      setGameState(next)
      if (status !== 'playing') finish(next, status === 'won')
      return true
    } catch (err) {
      console.error('Error submitting guess:', err)
      const info = describeError(err, "Couldn't submit that guess.")
      setGuessError(`${info.message} Your guess wasn't counted.`)
      return false
    }
  }

  const streakNow = currentStreak(streak, gameState.date, gameState.gameStatus === 'lost')
  const finished = gameState.gameStatus !== 'playing'
  // Cheap (one localStorage scan) and only needed once the game is over.
  const dailyStats = finished ? computeDailyStats(gameState.date) : null

  let body: React.ReactNode
  if (loading) {
    body = <LoadingState label="Pulling today's player…" />
  } else if (error) {
    body = (
      <ErrorState error={error} onRetry={() => loadDailyChallenge(gameState.difficulty)} />
    )
  } else {
    const locked = gameState.guesses.length > 0 || finished
    body = (
      <>
        <OptionPicker
          label="Difficulty"
          options={DIFFICULTY_OPTIONS}
          value={gameState.difficulty}
          onChange={handleDifficultyChange}
          disabled={locked}
        />
        {locked && !finished && (
          <p className="locked-note">Difficulty is locked once you've guessed.</p>
        )}
        <GameBoard gameState={gameState} onGuess={handleGuess} guessError={guessError} />
      </>
    )
  }

  return (
    <div className="game-page">
      {!loading && !error && revealId && revealError && (
        <p className="inline-error" role="alert">
          {revealError}{' '}
          <button
            type="button"
            className="button-secondary"
            onClick={() => setRevealAttempt((n) => n + 1)}
          >
            Retry
          </button>
        </p>
      )}
      {!loading && !error && dailyStats && (
        <ResultTicket
          won={gameState.gameStatus === 'won'}
          player={gameState.currentPlayer}
          trail={outcomesFor(gameState)}
          maxGuesses={gameState.maxGuesses}
          difficulty={gameState.difficulty}
          date={gameState.date}
          stats={{
            streak: dailyStats.current,
            played: dailyStats.played,
            winRate: dailyStats.winRate,
          }}
          focusOnMount={justFinished}
          onNewPuzzle={() => loadDailyChallenge(gameState.difficulty)}
          actions={
            <>
              <button type="button" className="button-secondary" onClick={() => onSwitchMode('endless')}>
                Play Endless
              </button>
              <button type="button" className="button-secondary" onClick={() => onSwitchMode('mascot')}>
                Play Mascot
              </button>
            </>
          }
        />
      )}
      <div className="game-container">
        <div className="daily-status">
          <span>
            {gameState.date ? formatShortDate(gameState.date) : 'Today'} ·{' '}
            <b>{DIFFICULTY_LABEL[gameState.difficulty]}</b>
          </span>
          {streakNow > 0 && (
            <span className="streak" aria-label={`${streakNow} day streak`}>
              🔥 <b>{streakNow}</b> day streak
            </span>
          )}
        </div>
        <p className="mode-intro">Where did today's mystery player go to college?</p>
        {body}
      </div>
    </div>
  )
}

export default GamePage

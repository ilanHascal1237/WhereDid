import React, { useCallback, useEffect, useRef, useState } from 'react'
import { gameService } from '../services/gameService'
import { Difficulty, GameState, GuessOutcome } from '../types'
import { hintsRevealedOf, mustResume, restoreSavedGame } from '../services/daily'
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
import { deviceGameDay, rememberServerToday } from '../services/serverDate'
import { CommunityStats, formatCommunityStats } from '../services/communityStats'
import './GamePage.css'
import { trackDailyStart, trackDailyFinish } from '../services/analytics' // analytics
import { syncReminders } from '../services/push'
import ReminderNudge from '../components/ReminderNudge'

type OtherMode = 'endless' | 'mascot'

interface GamePageProps {
  onSwitchMode: (mode: OtherMode) => void
  // Push is set up on the server: offer the reminder under the result.
  remindersAvailable?: boolean
  onOpenReminders?: () => void
}

// "Today" in GAME_TZ by the device clock, used only to pick a cached game to
// show instantly on mount, before the challenge request (always sent)
// answers. Saves are keyed by the server's date, which follows GAME_TZ, so
// the device's own zone would miss them for hours each day outside ET. It
// is NOT the source of truth for persistence or streak logic: the backend's
// `date` field (returned with every daily-challenge response) is, since the
// device clock can be wrong. Falls back to the device's local date if Intl
// can't resolve the zone.
const todayString = () => {
  const gameDay = deviceGameDay()
  if (gameDay) return gameDay
  const d = new Date()
  const mm = String(d.getMonth() + 1).padStart(2, '0')
  const dd = String(d.getDate()).padStart(2, '0')
  return `${d.getFullYear()}-${mm}-${dd}`
}

// After the countdown ends, keep asking until the server has rolled over
// (the device clock may be ahead of it): 5s, 10s, 20s, then every 30s,
// for about five minutes in all.
const ROLLOVER_ATTEMPTS = 12
const rolloverDelayMs = (attempt: number) => Math.min(30_000, 5_000 * 2 ** attempt)

const DIFFICULTY_LABEL: Record<Difficulty, string> = {
  easy: 'Easy',
  medium: 'Medium',
  hard: 'Hard',
}

const GamePage: React.FC<GamePageProps> = ({ onSwitchMode, remindersAvailable = false, onOpenReminders }) => {
  // Read once on mount: the game saved under today's key, shown
  // straight away. The challenge is fetched regardless, and if the server's
  // date differs (e.g. Pacific evening after the 00:00 ET rollover) the
  // board switches to the server's day.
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
        // Saves from before hidden hints load with none revealed.
        restoreSavedGame(initial.saved, today)
      : {
          currentPlayer: null,
          difficulty: loadJSON<Difficulty>('wheredid:difficulty', 'medium'),
          guesses: [],
          maxGuesses: 4,
          gameStatus: 'playing',
          hints: [],
          hintsRevealed: 0,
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
  // From the latest challenge response (newer API only); drive the countdown.
  const [reset, setReset] = useState<{ at?: string; timeZone?: string }>({})
  // "1,204 players today · 62% solved", for the date on the board.
  const [community, setCommunity] = useState<CommunityStats | null>(null)
  const rolloverTimer = useRef<number | undefined>(undefined)
  // Id of the latest challenge load. Only that one may update the board, so
  // a slower, older load (e.g. the first load still running when the player
  // picks another difficulty) can't replace the newer round.
  const loadSeq = useRef(0)

  /**
   * Load today's challenge at the given difficulty. Difficulty changes the
   * number of hints and guesses but not the player. `quiet` keeps the
   * current screen (no spinner, no error page) while it loads. Resolves to
   * the server's challenge date, or null if the request failed or a newer
   * load replaced it.
   */
  const loadDailyChallenge = useCallback(async (
    difficulty: Difficulty,
    { quiet = false }: { quiet?: boolean } = {}
  ): Promise<string | null> => {
    const seq = ++loadSeq.current
    const stale = () => seq !== loadSeq.current
    try {
      if (!quiet) {
        setLoading(true)
        setError(null)
      }
      const challenge = await gameService.getTodaysChallenge(difficulty)
      if (stale()) return null
      // The stats dialog judges the streak against it, from any mode.
      rememberServerToday(challenge.date)
      setReset({ at: challenge.nextResetAt, timeZone: challenge.timeZone })
      // Already played this server-date (e.g. the local-date cache missed
      // because of a timezone mismatch, or the countdown fired before the
      // server rolled over)? Resume it instead of handing out a fresh board.
      const existing = loadJSON<GameState | null>(dailyKey(challenge.date), null)
      // Same save, outside the mustResume() narrowing below.
      const savedDay: GameState | null = existing
      if (mustResume(existing)) {
        setGameState({ ...restoreSavedGame(existing, challenge.date), date: challenge.date })
        return challenge.date
      }
      const hints = await gameService.getHints(challenge.player.id, challenge.difficulty)
      if (stale()) return null
      // Hints opened before any guess (so the day isn't locked) survive a
      // reload, as long as it's the same player at the same difficulty.
      const keptHints =
        savedDay &&
        savedDay.currentPlayer?.id === challenge.player.id &&
        savedDay.difficulty === challenge.difficulty
          ? hintsRevealedOf({ hints, hintsRevealed: savedDay.hintsRevealed })
          : 0
      setGameState((prev) =>
        // A guess made on the cached board while this loaded wins.
        prev.date === challenge.date && mustResume(prev)
          ? prev
          : {
              ...prev,
              currentPlayer: challenge.player,
              difficulty: challenge.difficulty,
              maxGuesses: challenge.maxGuesses,
              guesses: [],
              guessOutcomes: [],
              gameStatus: 'playing',
              hints,
              hintsRevealed: keptHints,
              roundToken: challenge.roundToken,
              // Server's canonical date for this challenge — the source of
              // truth for the storage key and streak logic below.
              date: challenge.date,
            }
      )
      trackDailyStart(challenge.date, challenge.difficulty, challenge.player.league) // analytics
      return challenge.date
    } catch (err) {
      if (stale()) return null
      console.error(err)
      if (!quiet) setError(describeError(err, "Failed to load today's challenge."))
      return null
    } finally {
      // Only the latest load ends the spinner (even one an older load
      // started); a superseded one leaves it to the newer load.
      if (!stale()) setLoading(false)
    }
  }, [])

  // Always ask the server which day it is; a cached game only covers the
  // wait (quietly) and is kept when the server agrees.
  useEffect(() => {
    const saved = initial.saved
    const difficulty = loadJSON<Difficulty>('wheredid:difficulty', saved?.difficulty ?? 'medium')
    loadDailyChallenge(difficulty, { quiet: !!saved })
  }, [initial, loadDailyChallenge])

  useEffect(() => () => window.clearTimeout(rolloverTimer.current), [])

  // Countdown finished: load the new day, retrying while the server still
  // returns the date already shown.
  const shownDate = gameState.date
  const handleNewPuzzle = useCallback(() => {
    window.clearTimeout(rolloverTimer.current)
    const attempt = async (n: number) => {
      const difficulty = loadJSON<Difficulty>('wheredid:difficulty', 'medium')
      const date = await loadDailyChallenge(difficulty, { quiet: true })
      if (date && date !== shownDate) return
      if (n + 1 < ROLLOVER_ATTEMPTS) {
        rolloverTimer.current = window.setTimeout(() => attempt(n + 1), rolloverDelayMs(n))
      }
    }
    attempt(0)
  }, [shownDate, loadDailyChallenge])

  // Persist progress so a refresh doesn't reset today's game. Keyed by the
  // server's canonical date (gameState.date) rather than the browser's
  // local date, so a client/server timezone mismatch can't cause this to
  // read back under the wrong key later.
  useEffect(() => {
    if (gameState.currentPlayer) saveJSON(dailyKey(gameState.date || today), gameState)
  }, [gameState, today])

  // A finished game without the answer (the final guess response was lost,
  // e.g. a reload mid-request): fetch only the answer with the finished
  // round's token. The guesses are already committed, so a failure here
  // never hands out another guess.
  const revealToken = gameState.roundToken
  const revealId =
    gameState.gameStatus !== 'playing' &&
    gameState.currentPlayer &&
    !gameState.currentPlayer.college &&
    revealToken
      ? gameState.currentPlayer.id
      : null
  useEffect(() => {
    if (!revealId || !revealToken) return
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
      hintsUsed: hintsRevealedOf(state),
    })
    if (won) {
      recordDailyWin(streak, date)
      // Show what was saved, not the in-memory result: with storage blocked
      // nothing was, and the ticket (read from storage) shows no streak, so
      // the badge above the board must agree with it.
      setStreak(loadStreak())
    }
    trackDailyFinish(state, won, state.guesses.length) // analytics
    // Tell the reminder service today is played (and the new streak), so
    // today's reminder is skipped and tomorrow's mentions the streak.
    syncReminders()
  }

  // One more hint, in order, never past what the round has. Saved with the
  // game by the persistence effect above, so a reload keeps it open.
  const handleRevealHint = () => {
    setGameState((prev) =>
      prev.gameStatus === 'playing'
        ? { ...prev, hintsRevealed: Math.min(hintsRevealedOf(prev) + 1, prev.hints.length) }
        : prev
    )
  }

  const handleGuess = async (guessedCollege: string): Promise<boolean> => {
    if (!gameState.currentPlayer || gameState.gameStatus !== 'playing') return false
    if (!gameState.roundToken) {
      // Only an old save shown before today's round has loaded has no token.
      setGuessError("Today's round is still loading. Try again in a moment.")
      return false
    }
    setGuessError(null)
    let ended: { state: GameState; won: boolean } | null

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
      const status = result.outcome

      const next: GameState = {
        ...gameState,
        // Includes the college once the round is over
        currentPlayer: result.player || gameState.currentPlayer,
        guesses,
        guessOutcomes,
        gameStatus: status,
        roundToken: result.roundToken,
      }
      // Commit the guess before anything else; if the answer is missing
      // the effect above fetches it separately.
      setGameState(next)
      ended = status === 'playing' ? null : { state: next, won: status === 'won' }
    } catch (err) {
      console.error('Error submitting guess:', err)
      const info = describeError(err, "Couldn't submit that guess.")
      setGuessError(`${info.message} Your guess wasn't counted.`)
      return false
    }
    // Outside the try: the guess is already counted, so a failure saving the
    // result (e.g. corrupt localStorage) must not report it as not counted.
    if (ended) finish(ended.state, ended.won)
    return true
  }

  const streakNow = currentStreak(streak, gameState.date, gameState.gameStatus === 'lost')
  const finished = gameState.gameStatus !== 'playing'

  // Community stats for today: fetched when the day loads and again when the
  // game ends, so the player's own finish shows up once the server's
  // minute-long cache turns over. Shown only when the server's day matches
  // the board's. Purely decorative, so a failure just leaves the line out.
  const statsDate = gameState.date
  useEffect(() => {
    if (!statsDate) return
    let cancelled = false
    gameService
      .getDailyStats()
      .then((stats) => {
        if (!cancelled) setCommunity(stats)
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [statsDate, finished])
  // The solve rate waits until this board is finished, so it can't hint at
  // how hard the day is before the player has played.
  const communityLine =
    community && community.date === gameState.date ? formatCommunityStats(community, finished) : null
  // Cheap (one localStorage scan) and only needed once the game is over.
  const dailyStats = finished ? computeDailyStats(gameState.date) : null

  let body: React.ReactNode
  if (loading) {
    body = <LoadingState label="Pulling today's player…" />
  } else if (error) {
    body = (
      <ErrorState
        error={error}
        // The difficulty last asked for: a failed switch hasn't reached gameState yet.
        onRetry={() => loadDailyChallenge(loadJSON<Difficulty>('wheredid:difficulty', gameState.difficulty))}
      />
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
        <GameBoard
          gameState={gameState}
          onGuess={handleGuess}
          guessError={guessError}
          onRevealHint={handleRevealHint}
        />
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
          hintsUsed={hintsRevealedOf(gameState)}
          hintsTotal={gameState.hints.length}
          community={communityLine}
          stats={{
            streak: dailyStats.current,
            played: dailyStats.played,
            winRate: dailyStats.winRate,
          }}
          focusOnMount={justFinished}
          resetAt={reset.at}
          timeZone={reset.timeZone}
          onNewPuzzle={handleNewPuzzle}
          afterCountdown={
            remindersAvailable && onOpenReminders ? <ReminderNudge onOpen={onOpenReminders} /> : undefined
          }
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
          {communityLine && <span className="community-stats">{communityLine}</span>}
        </div>
        <p className="mode-intro">Where did today's mystery player go to college?</p>
        {body}
      </div>
    </div>
  )
}

export default GamePage

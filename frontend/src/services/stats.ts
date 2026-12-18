import { Difficulty, GameState, League } from '../types'
import { loadDailyResults, loadJSON, saveJSON } from './storage'

/**
 * Everything the Stats view and the Daily results card need, derived from
 * what is already in localStorage. Nothing here talks to the backend.
 *
 * Keys (unchanged from before this module existed, so old data still counts):
 *   wheredid:dailyResults       { [date]: DailyResult } finished games
 *   wheredid:daily:YYYY-MM-DD   GameState for that day's Daily (also read,
 *                               so games from before dailyResults count)
 *   wheredid:streak             { count, lastWonDate, best? }
 *   wheredid:best:<mode key>    best Endless / Mascot score per settings
 */

export const DAILY_PREFIX = 'wheredid:daily:'
export const STREAK_KEY = 'wheredid:streak'

export const dailyKey = (date: string) => `${DAILY_PREFIX}${date}`

export interface Streak {
  count: number
  lastWonDate: string | null
  // Longest streak ever. Added later, so may be missing on old saves.
  best?: number
}

// Treat "YYYY-MM-DD" strings as plain calendar dates (no timezone attached)
// by parsing them as UTC, so comparing two server-provided dates doesn't
// depend on the browser's local clock or DST.
const parseCalendarDate = (date: string) => {
  const [y, m, d] = date.split('-').map(Number)
  return Date.UTC(y, m - 1, d)
}

const ONE_DAY_MS = 24 * 60 * 60 * 1000

export const isNextCalendarDay = (prevDate: string, nextDate: string) =>
  parseCalendarDate(nextDate) - parseCalendarDate(prevDate) === ONE_DAY_MS

export const loadStreak = (): Streak =>
  loadJSON<Streak>(STREAK_KEY, { count: 0, lastWonDate: null })

/**
 * Record a Daily win for the server's canonical `date`. Idempotent: winning
 * the same date twice (e.g. replaying after a refresh) changes nothing, and
 * a win for an older date (a stale tab finishing yesterday's game) never
 * moves the streak backwards.
 */
export function recordDailyWin(streak: Streak, date: string): Streak {
  if (streak.lastWonDate && date <= streak.lastWonDate) return streak
  const count =
    streak.lastWonDate && isNextCalendarDay(streak.lastWonDate, date) ? streak.count + 1 : 1
  const next = { count, lastWonDate: date, best: Math.max(streak.best ?? 0, count) }
  saveJSON(STREAK_KEY, next)
  return next
}

/**
 * The streak as of `date` (the challenge being shown). The stored count is
 * only live if the last win was that day or the day before; otherwise the
 * player missed a day and the streak is really 0, even though storage still
 * holds the old count until the next win resets it. Likewise a loss on
 * `date` (`lostOnDate`) ends the streak, though storage keeps the count
 * (and `best`) until the next win starts a new one.
 */
export function currentStreak(streak: Streak, date: string | null, lostOnDate = false): number {
  if (!streak.lastWonDate || !date || lostOnDate) return 0
  if (streak.lastWonDate === date || isNextCalendarDay(streak.lastWonDate, date)) {
    return streak.count
  }
  return 0
}

/**
 * The newest date with a saved Daily board, finished or not. The Daily page
 * saves the board as soon as the server's challenge loads, so this is the
 * server's "today" as of the player's last visit to Daily. Null when storage
 * holds no Daily or is blocked.
 */
export function latestDailyDate(): string | null {
  let latest: string | null = null
  try {
    for (let i = 0; i < window.localStorage.length; i++) {
      const key = window.localStorage.key(i)
      if (!key?.startsWith(DAILY_PREFIX)) continue
      const date = key.slice(DAILY_PREFIX.length)
      if (/^\d{4}-\d{2}-\d{2}$/.test(date) && (!latest || date > latest)) latest = date
    }
  } catch {
    // Storage blocked.
  }
  return latest
}

export interface DailyRecord {
  date: string
  status: 'won' | 'lost'
  guesses: number
  maxGuesses: number
  difficulty: Difficulty
}

/** All finished Daily games in localStorage, oldest first. */
export function loadDailyHistory(): DailyRecord[] {
  const byDate = new Map<string, DailyRecord>()
  // Legacy source: per-day saved GameState.
  try {
    for (let i = 0; i < window.localStorage.length; i++) {
      const key = window.localStorage.key(i)
      if (!key?.startsWith(DAILY_PREFIX)) continue
      const state = loadJSON<GameState | null>(key, null)
      if (!state || state.gameStatus === 'playing') continue
      const date = state.date || key.slice(DAILY_PREFIX.length)
      byDate.set(date, {
        date,
        status: state.gameStatus,
        guesses: state.guesses.length,
        maxGuesses: state.maxGuesses,
        difficulty: state.difficulty,
      })
    }
  } catch {
    // Storage blocked: no history to show.
  }
  // Explicit results win over the legacy source.
  for (const [date, r] of Object.entries(loadDailyResults())) {
    byDate.set(date, {
      date,
      status: r.won ? 'won' : 'lost',
      guesses: r.guesses,
      maxGuesses: r.maxGuesses,
      difficulty: r.difficulty as Difficulty,
    })
  }
  return [...byDate.values()].sort((a, b) => a.date.localeCompare(b.date))
}

/** Longest run of consecutive won days in the history. */
function longestRun(history: DailyRecord[]): number {
  let best = 0
  let run = 0
  let prev: string | null = null
  for (const r of history) {
    if (r.status !== 'won') {
      run = 0
      prev = null
      continue
    }
    run = prev && isNextCalendarDay(prev, r.date) ? run + 1 : 1
    best = Math.max(best, run)
    prev = r.date
  }
  return best
}

export interface DailyStats {
  played: number
  won: number
  winRate: number
  current: number
  best: number
  // distribution[n] = wins that took n+1 guesses
  distribution: number[]
  recent: DailyRecord[]
}

export function computeDailyStats(today: string | null): DailyStats {
  const history = loadDailyHistory()
  const streak = loadStreak()
  const won = history.filter((r) => r.status === 'won')
  const maxGuesses = Math.max(6, ...history.map((r) => r.maxGuesses))
  const distribution = Array.from({ length: maxGuesses }, () => 0)
  for (const r of won) if (r.guesses > 0) distribution[r.guesses - 1]++
  const lostToday = history.some((r) => r.date === today && r.status === 'lost')
  const current = currentStreak(streak, today, lostToday)
  return {
    played: history.length,
    won: won.length,
    winRate: history.length ? Math.round((won.length / history.length) * 100) : 0,
    current,
    best: Math.max(streak.best ?? 0, streak.count, longestRun(history), current),
    distribution,
    recent: history.slice(-14),
  }
}

/**
 * Daily stats for the stats dialog, which can open from any mode. The streak
 * is judged as of the latest of: the server's today (`serverToday`, null
 * when unknown), the newest saved Daily board (the server's today when the
 * player last opened Daily) and the newest finished game. So a missed day
 * shows 0 even if Daily hasn't loaded today, and without the server's date
 * it falls back to what storage knows.
 */
export function dailyStatsAsOf(serverToday: string | null): DailyStats {
  const history = loadDailyHistory()
  const candidates = [
    serverToday && /^\d{4}-\d{2}-\d{2}$/.test(serverToday) ? serverToday : null,
    latestDailyDate(),
    history.length ? history[history.length - 1].date : null,
  ]
  const asOf = candidates.reduce<string | null>((a, b) => (b && (!a || b > a) ? b : a), null)
  return computeDailyStats(asOf)
}

export const bestScoreKey = {
  endless: (league: League, difficulty: Difficulty) => `endless:${league}:${difficulty}`,
  mascot: (difficulty: Difficulty) => `mascot:${difficulty}`,
}

export const loadBestScore = (key: string) => loadJSON<number>(`wheredid:best:${key}`, 0)
export const saveBestScore = (key: string, score: number) =>
  saveJSON(`wheredid:best:${key}`, score)

const DIFFICULTY_LABEL: Record<Difficulty, string> = {
  easy: 'Easy',
  medium: 'Medium',
  hard: 'Hard',
}

const SHARE_SQUARE: Record<'correct' | 'close' | 'wrong', string> = {
  correct: '🟩',
  close: '🟨',
  wrong: '🟥',
}

/** "2026-12-15" -> "Dec 15", without any time zone shifting. */
export function formatShortDate(date: string | null): string {
  if (!date) return ''
  const [y, m, d] = date.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    timeZone: 'UTC',
  })
}

/**
 * Spoiler-free share text:
 *   WhereDid · Dec 15 · Easy
 *   🟥 🟥 🟩  3/6 · 💡1   (the 💡 part only when hints were used)
 *   🔥 12 day streak
 *   https://wheredid.pages.dev   (when a url is given, so friends can play)
 */
export function buildShareText(opts: {
  date: string | null
  difficulty: Difficulty
  trail: ('correct' | 'close' | 'wrong')[]
  maxGuesses: number
  won: boolean
  streak: number
  // Hints revealed. Shown as "· 💡N" only when at least one was used, so a
  // no-hint solve reads clean.
  hintsUsed?: number
  // Link to the game, added as the last line so the shared result invites
  // others to play. The caller passes the site's own origin.
  url?: string
}): string {
  const lines = [
    ['WhereDid', formatShortDate(opts.date), DIFFICULTY_LABEL[opts.difficulty]]
      .filter(Boolean)
      .join(' · '),
    `${opts.trail.map((t) => SHARE_SQUARE[t]).join(' ')}  ${opts.won ? opts.trail.length : 'X'}/${opts.maxGuesses}` +
      (opts.hintsUsed ? ` · 💡${opts.hintsUsed}` : ''),
  ]
  if (opts.streak > 0) lines.push(`🔥 ${opts.streak} day streak`)
  if (opts.url) lines.push(opts.url)
  return lines.join('\n')
}

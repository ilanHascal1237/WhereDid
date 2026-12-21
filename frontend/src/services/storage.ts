/**
 * localStorage helpers that never throw (private mode, blocked storage, etc.)
 */
export function loadJSON<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key)
    return raw ? (JSON.parse(raw) as T) : fallback
  } catch {
    return fallback
  }
}

export function saveJSON(key: string, value: unknown) {
  try {
    window.localStorage.setItem(key, JSON.stringify(value))
  } catch {
    // Progress just won't persist across refreshes
  }
}

/**
 * Finished Daily games, keyed by the server's canonical challenge date
 * ("YYYY-MM-DD"). Keying by date makes recording idempotent: replaying or
 * refreshing a finished day overwrites the same entry instead of counting
 * twice.
 */
export interface DailyResult {
  won: boolean
  guesses: number
  maxGuesses: number
  // Only on days played before the Daily had one set of rules.
  difficulty?: string
  // Hints revealed before the game ended. Optional on older entries.
  hintsUsed?: number
}

export const DAILY_RESULTS_KEY = 'wheredid:dailyResults'

export const loadDailyResults = (): Record<string, DailyResult> =>
  loadJSON<Record<string, DailyResult>>(DAILY_RESULTS_KEY, {})

export function recordDailyResult(date: string, result: DailyResult) {
  const all = loadDailyResults()
  if (all[date]) return // first finish of the day is the one that counts
  all[date] = result
  saveJSON(DAILY_RESULTS_KEY, all)
}

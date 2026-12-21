// "1,204 players today · 62% solved" for the Daily, from GET /game/daily-stats.
// The counts come from anonymous analytics, so they run a little low
// (browsers that block /events aren't counted).
//
// The server decides when there's enough to show: below its minimum (10
// players) every count is null, and solvedRate (solved ÷ finished) is null
// until someone finishes. The rate is only shown once this player has
// played, so it can't hint at how hard the day is beforehand.
//
// byDifficulty is how today's players did at each difficulty ("solved in
// X"). The server sends the counts and the browser works out this player's
// standing itself, so looking at it never sends their result anywhere. It's
// only shown on the result ticket, once the player has finished.

import type { Difficulty } from '../types'

/**
 * How today's players did at one difficulty, from the server's own record of
 * each finished round (one per player, so replays don't count twice).
 * `solvedIn[i]` is the number who solved it in `i + 1` guesses.
 */
export interface Distribution {
  finished: number
  solvedIn: number[]
  missed: number
}

export interface CommunityStats {
  date: string
  players: number
  /** Whole percent of finishers who solved it, or null when nobody has finished. */
  solvedRate: number | null
}

/**
 * The day's distributions. Parsed apart from the players line: they come from
 * the server's own record of each round, so they can be there even when the
 * line is hidden (players whose browsers block analytics are in them).
 */
export interface SolvedInStats {
  date: string
  /** Null below the server's player floor for that difficulty. */
  byDifficulty: Record<Difficulty, Distribution | null>
}

const isCount = (n: unknown): n is number => typeof n === 'number' && Number.isInteger(n) && n >= 0

/**
 * The API response, or null if there's nothing to show (below the server's
 * minimum) or it isn't the expected shape.
 */
export function parseCommunityStats(data: unknown): CommunityStats | null {
  if (!data || typeof data !== 'object') return null
  const { date, players, solvedRate } = data as Record<string, unknown>
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null
  if (!isCount(players) || players <= 0) return null
  if (solvedRate === null) return { date, players, solvedRate: null }
  if (!isCount(solvedRate) || solvedRate > 100) return null
  return { date, players, solvedRate }
}

/** One difficulty's entry, or null if it isn't a consistent distribution. */
export function parseDistribution(data: unknown): Distribution | null {
  if (!data || typeof data !== 'object') return null
  const { finished, solvedIn, missed } = data as Record<string, unknown>
  if (!isCount(finished) || finished <= 0 || !isCount(missed)) return null
  if (!Array.isArray(solvedIn) || solvedIn.length === 0 || solvedIn.length > 10 || !solvedIn.every(isCount)) {
    return null
  }
  const counts = solvedIn as number[]
  if (counts.reduce((a, b) => a + b, 0) + missed !== finished) return null
  return { finished, solvedIn: [...counts], missed }
}

/**
 * `byDifficulty` from the same response, or null when there's none (an older
 * API) or the date isn't usable. A bad entry is null, like one below the floor.
 */
export function parseSolvedIn(data: unknown): SolvedInStats | null {
  if (!data || typeof data !== 'object') return null
  const { date, byDifficulty } = data as Record<string, unknown>
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null
  if (!byDifficulty || typeof byDifficulty !== 'object') return null
  const entries = byDifficulty as Record<string, unknown>
  return {
    date,
    byDifficulty: {
      easy: parseDistribution(entries.easy),
      medium: parseDistribution(entries.medium),
      hard: parseDistribution(entries.hard),
    },
  }
}

/** Whole percent, half up; never 0 when n > 0 or 100 when n < total. */
export function percentOf(n: number, total: number): number {
  if (total <= 0) return 0
  const pct = Math.round((n * 100) / total)
  if (n > 0 && pct === 0) return 1
  if (n < total && pct === 100) return 99
  return pct
}

const DIFFICULTY_LABEL: Record<Difficulty, string> = { easy: 'Easy', medium: 'Medium', hard: 'Hard' }

/**
 * "Better than 64% of 612 Medium players today", for this player's result
 * (`guesses` used, `won` or not) against today's players at the same
 * difficulty. "Better than" counts the finishers whose result was strictly
 * worse: more guesses, or a miss. A miss is worse than any solve.
 *
 * - Nobody did better: "Tied for the best result today".
 * - Solved, but nobody did worse, or missed: the solve rate at this
 *   difficulty instead of a 0%.
 * - Null when the result doesn't fit the distribution.
 */
export function formatStanding(
  dist: Distribution,
  difficulty: Difficulty,
  won: boolean,
  guesses: number
): string | null {
  const max = dist.solvedIn.length
  const label = DIFFICULTY_LABEL[difficulty]
  const finished = dist.finished.toLocaleString('en-US')
  const noun = dist.finished === 1 ? 'player' : 'players'
  const solved = dist.finished - dist.missed
  const rateLine = `${percentOf(solved, dist.finished)}% of ${finished} ${label} ${noun} solved it today`
  if (!won) return rateLine
  if (!Number.isInteger(guesses) || guesses < 1 || guesses > max) return null
  const better = dist.solvedIn.slice(0, guesses - 1).reduce((a, b) => a + b, 0)
  if (better === 0) return 'Tied for the best result today'
  const worse = dist.solvedIn.slice(guesses).reduce((a, b) => a + b, 0) + dist.missed
  if (worse === 0) return rateLine
  // Floor, not round: "better than" should never overstate.
  const pct = Math.max(1, Math.min(99, Math.floor((worse * 100) / dist.finished)))
  return `Better than ${pct}% of ${finished} ${label} ${noun} today`
}

export interface DistributionRow {
  /** "1".."n" guesses, or "Missed". */
  label: string
  /** Screen-reader text: "2 guesses: 31% of players, including you". */
  description: string
  percent: number
  isYou: boolean
}

/** One bar per guess count plus Missed, each as a percent of finishers. */
export function distributionRows(dist: Distribution, won: boolean, guesses: number): DistributionRow[] {
  const rows = dist.solvedIn.map((n, i) => ({ label: String(i + 1), n, isYou: won && guesses === i + 1 }))
  rows.push({ label: 'Missed', n: dist.missed, isYou: !won })
  return rows.map(({ label, n, isYou }) => {
    const percent = n === 0 ? 0 : percentOf(n, dist.finished)
    const what = label === 'Missed' ? 'Missed' : `${label} guess${label === '1' ? '' : 'es'}`
    return {
      label,
      percent,
      isYou,
      description: `${what}: ${percent}% of players${isYou ? ', including you' : ''}`,
    }
  })
}

/**
 * The display line, or null when there's nothing to show. The solve rate is
 * added only once the player has finished (`played`) and someone has a
 * result to count.
 */
export function formatCommunityStats(stats: CommunityStats | null, played: boolean): string | null {
  if (!stats || stats.players <= 0) return null
  const players = stats.players.toLocaleString('en-US')
  const noun = stats.players === 1 ? 'player' : 'players'
  const line = `${players} ${noun} today`
  return played && stats.solvedRate !== null ? `${line} · ${stats.solvedRate}% solved` : line
}

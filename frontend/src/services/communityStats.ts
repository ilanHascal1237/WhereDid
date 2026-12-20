// "1,204 players today · 62% solved" for the Daily, from GET /game/daily-stats.
// The counts come from anonymous analytics, so they run a little low
// (browsers that block /events aren't counted).
//
// The server decides when there's enough to show: below its minimum (10
// players) every count is null, and solvedRate (solved ÷ finished) is null
// until someone finishes. The rate is only shown once this player has
// played, so it can't hint at how hard the day is beforehand.

export interface CommunityStats {
  date: string
  players: number
  /** Whole percent of finishers who solved it, or null when nobody has finished. */
  solvedRate: number | null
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

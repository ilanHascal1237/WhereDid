// "1,204 players today · 62% solved" for the Daily, from GET /game/daily-stats.
// The counts come from anonymous analytics, so they run a little low
// (browsers that block /events aren't counted).

export interface CommunityStats {
  date: string
  players: number
  solved: number
}

const isCount = (n: unknown): n is number => typeof n === 'number' && Number.isInteger(n) && n >= 0

/** The API response, or null if it isn't the expected shape. */
export function parseCommunityStats(data: unknown): CommunityStats | null {
  if (!data || typeof data !== 'object') return null
  const { date, players, solved } = data as Record<string, unknown>
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null
  if (!isCount(players) || !isCount(solved)) return null
  return { date, players, solved: Math.min(solved, players) }
}

/**
 * Share of players who solved it, as a whole percent. Never shows 0% when
 * someone solved it, or 100% when someone didn't.
 */
export function solvedPercent({ players, solved }: Pick<CommunityStats, 'players' | 'solved'>): number {
  if (players <= 0) return 0
  const pct = Math.round((solved / players) * 100)
  if (solved > 0 && pct === 0) return 1
  if (solved < players && pct === 100) return 99
  return pct
}

/** The display line, or null when there's nothing worth showing yet. */
export function formatCommunityStats(stats: CommunityStats | null): string | null {
  if (!stats || stats.players <= 0) return null
  const players = stats.players.toLocaleString('en-US')
  const noun = stats.players === 1 ? 'player' : 'players'
  return `${players} ${noun} today · ${solvedPercent(stats)}% solved`
}

// "1,204 opened · 1,010 finished · 62% solved" for the Daily, from GET /game/daily-stats.
// The counts come from anonymous analytics, so they run a little low
// (browsers that block /events aren't counted).
//
// The count shows from the first player. The solve rate (solved ÷ finished) is
// null until someone finishes, and only shown once this player has played, so
// it can't hint at how hard the day is beforehand.
//
// results is how all of today's Daily players did ("solved in X"). The server sends the counts
// and the browser works out this player's standing itself, so looking at it
// never sends their result anywhere. It's only shown on the result ticket,
// once the player has finished.

/**
 * How today's Daily players did, from the server's own record of each
 * finished round (one per player, so replays don't count twice).
 * `solvedIn[i]` is the number who solved it in `i + 1` guesses.
 */
export interface Distribution {
  finished: number
  solvedIn: number[]
  missed: number
}

export interface CommunityStats {
  date: string
  /** Everyone who opened the Daily, whether or not they guessed. */
  players: number
  /** How many of them finished, or null when the server doesn't say. */
  finished: number | null
  /** Whole percent of finishers who solved it, or null when nobody has finished. */
  solvedRate: number | null
}

/**
 * The day's distribution. Parsed apart from the players line: it comes from
 * the server's own record of each round, so it can be there even when the
 * line is hidden (players whose browsers block analytics are in it).
 */
export interface SolvedInStats {
  date: string
  /** Null until someone finishes. */
  results: Distribution | null
}

const isCount = (n: unknown): n is number => typeof n === 'number' && Number.isInteger(n) && n >= 0

/**
 * The API response, or null if nobody has played yet or it isn't the
 * expected shape.
 */
export function parseCommunityStats(data: unknown): CommunityStats | null {
  if (!data || typeof data !== 'object') return null
  const { date, players, finished, solvedRate } = data as Record<string, unknown>
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null
  if (!isCount(players) || players <= 0) return null
  const stats = { date, players, finished: isCount(finished) ? finished : null }
  if (solvedRate === null) return { ...stats, solvedRate: null }
  if (!isCount(solvedRate) || solvedRate > 100) return null
  return { ...stats, solvedRate }
}

/** The day's results, or null if they aren't a consistent distribution. */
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
 * `results` from the same response, or null when there's none (an older
 * API) or the date isn't usable. A bad entry is null, like a day with no results.
 */
export function parseSolvedIn(data: unknown): SolvedInStats | null {
  if (!data || typeof data !== 'object') return null
  const { date, results } = data as Record<string, unknown>
  if (typeof date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(date)) return null
  if (!('results' in (data as object))) return null
  return { date, results: parseDistribution(results) }
}

/** Whole percent, half up; never 0 when n > 0 or 100 when n < total. */
export function percentOf(n: number, total: number): number {
  if (total <= 0) return 0
  const pct = Math.round((n * 100) / total)
  if (n > 0 && pct === 0) return 1
  if (n < total && pct === 100) return 99
  return pct
}

/**
 * The distribution with this player's own result in it. The server's counts
 * are up to a minute old, so right after finishing they can miss it; on a
 * small day that would hide the block or mark a 0% bar as theirs.
 *
 * `before` is the distribution fetched while they were still playing (null
 * when nobody had finished): unless the count at their result has gone up
 * since, they aren't in yet, so add them. Without it (a board that was
 * already finished when the page loaded), add them only when nobody is
 * counted at their result.
 */
export function withOwnResult(
  dist: Distribution | null,
  won: boolean,
  guesses: number,
  before?: Distribution | null
): Distribution {
  const { finished, solvedIn, missed } = dist ?? { finished: 0, solvedIn: [], missed: 0 }
  const countAt = (d: Distribution | null | undefined) => (won ? d?.solvedIn[guesses - 1] : d?.missed) ?? 0
  if (dist && countAt(dist) > countAt(before)) return dist
  const padded = Array.from({ length: Math.max(solvedIn.length, guesses) }, (_, i) => solvedIn[i] ?? 0)
  if (won) padded[guesses - 1] += 1
  return { finished: finished + 1, solvedIn: padded, missed: won ? missed : missed + 1 }
}

/** The result ticket's headline and the smaller line under it. */
export interface Standing {
  title: string
  detail: string
}

const guessCount = (n: number) => `${n} ${n === 1 ? 'guess' : 'guesses'}`

/**
 * How this player's result (`guesses` used, `won` or not) sits among
 * everyone who finished today's Daily.
 *
 * - Nobody else has finished: "You're the first to finish".
 * - Solved, and someone did strictly worse (more guesses, or a miss):
 *   "You beat 63% of players".
 * - Solved, but nobody did worse: a 0% would be a put-down, and it means
 *   nobody missed, so "Everyone solved it today" with the commonest result.
 * - Missed: how many others did too, or how many solved it.
 * - Null when the result doesn't fit the distribution.
 */
export function describeStanding(dist: Distribution, won: boolean, guesses: number): Standing | null {
  if (dist.finished === 1) {
    return { title: "You're the first to finish", detail: 'Come back later to see how others did' }
  }
  const finished = dist.finished.toLocaleString('en-US')
  if (!won) {
    if (dist.missed > 1) {
      return {
        title: "You're not the only one",
        detail: `${dist.missed.toLocaleString('en-US')} of ${finished} players missed it today`,
      }
    }
    const solved = (dist.finished - dist.missed).toLocaleString('en-US')
    return { title: 'You missed this one', detail: `${solved} of ${finished} players solved it today` }
  }
  if (!Number.isInteger(guesses) || guesses < 1 || guesses > dist.solvedIn.length) return null
  const worse = dist.solvedIn.slice(guesses).reduce((a, b) => a + b, 0) + dist.missed
  if (worse > 0) {
    // Floor, not round: "You beat" should never overstate.
    const pct = Math.max(1, Math.min(99, Math.floor((worse * 100) / dist.finished)))
    return { title: `You beat ${pct}% of players`, detail: `${finished} players have finished today` }
  }
  const most = Math.max(...dist.solvedIn)
  const inGuesses = guessCount(dist.solvedIn.indexOf(most) + 1)
  const who =
    most < dist.finished
      ? `${most.toLocaleString('en-US')} of ${finished} players`
      : dist.finished === 2
        ? 'Both players'
        : `All ${finished} players`
  return { title: 'Everyone solved it today', detail: `${who} got it in ${inGuesses}` }
}

export interface DistributionRow {
  /** "1 guess", "2 guesses" and so on, or "Missed". */
  label: string
  /** Screen-reader text: "2 guesses: 31% of players, including you". */
  description: string
  percent: number
  isYou: boolean
}

/**
 * One bar per guess count plus Missed, each as a percent of finishers. There
 * is a bar for every guess the board allows (`maxGuesses`), even ones nobody
 * reached today, and for any count someone reached on an older, longer round.
 */
export function distributionRows(
  dist: Distribution,
  won: boolean,
  guesses: number,
  maxGuesses: number
): DistributionRow[] {
  const length = Math.max(dist.solvedIn.length, maxGuesses)
  const rows = Array.from({ length }, (_, i) => ({
    label: guessCount(i + 1),
    n: dist.solvedIn[i] ?? 0,
    isYou: won && guesses === i + 1,
  }))
  rows.push({ label: 'Missed', n: dist.missed, isYou: !won })
  return rows.map(({ label, n, isYou }) => {
    const percent = n === 0 ? 0 : percentOf(n, dist.finished)
    return {
      label,
      percent,
      isYou,
      description: `${label}: ${percent}% of players${isYou ? ', including you' : ''}`,
    }
  })
}

/**
 * The display line, or null when there's nothing to show: "1,204 players
 * today" while playing, then "1,204 opened · 1,010 finished · 62% solved" once
 * the player has finished (`played`) and someone has a result to count. The
 * rate is a share of finishers, so their number goes beside it.
 */
export function formatCommunityStats(stats: CommunityStats | null, played: boolean): string | null {
  if (!stats || stats.players <= 0) return null
  const players = stats.players.toLocaleString('en-US')
  if (played && stats.solvedRate !== null && stats.finished) {
    return `${players} opened · ${stats.finished.toLocaleString('en-US')} finished · ${stats.solvedRate}% solved`
  }
  return `${players} ${stats.players === 1 ? 'player' : 'players'} today`
}

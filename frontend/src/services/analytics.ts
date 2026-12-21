/**
 * Fire-and-forget gameplay analytics (POST /events). Never awaits, never
 * throws, never blocks gameplay. The body is sent as text/plain so the browser
 * skips the CORS preflight. Per-guess events are recorded by the server, so
 * only outcomes the server can't see are sent from here.
 */
import { API_BASE_URL } from './gameService'
import { getClientId } from './clientId'
import { Difficulty, GameState } from '../types'
import type { SelfReportedBuckets } from './standing'

type EventType = 'daily_start' | 'daily_finish' | 'endless_end' | 'mascot_end'

export function trackEvent(type: EventType, props: Record<string, unknown> = {}) {
  try {
    fetch(`${API_BASE_URL}/events`, {
      method: 'POST',
      headers: { 'Content-Type': 'text/plain' },
      body: JSON.stringify({ type, cid: getClientId(), ...props }),
      keepalive: true,
    }).catch(() => {})
  } catch {
    // analytics must never affect the game
  }
}

// Send an event at most once per key (e.g. one daily_finish per date).
function once(key: string): boolean {
  try {
    const k = `wheredid:sent:${key}`
    if (window.localStorage.getItem(k)) return false
    window.localStorage.setItem(k, '1')
  } catch {
    // storage blocked: send anyway
  }
  return true
}

export function trackDailyStart(date: string, difficulty: Difficulty, league?: string) {
  if (once(`daily_start:${date}`)) trackEvent('daily_start', { date, difficulty, league })
}

/**
 * `buckets` are this player's streak, win rate and games played as bucket
 * indexes, never exact numbers (see standing.ts), or null to send none.
 */
export function trackDailyFinish(
  state: GameState,
  won: boolean,
  guesses: number,
  buckets: SelfReportedBuckets | null = null
) {
  const date = state.date
  if (!date || !once(`daily_finish:${date}`)) return
  trackEvent('daily_finish', {
    date,
    won,
    guesses,
    difficulty: state.difficulty,
    league: state.currentPlayer?.league,
    ...(buckets ?? {}),
  })
}

/**
 * End of an Endless or Mascot run. `bestScoreKey` is StreakGame's key, e.g.
 * "endless:NBA:easy", "endless:all:hard" or "mascot:medium".
 */
export function trackStreakEnd(bestScoreKey: string, score: number) {
  const parts = bestScoreKey.split(':')
  const mode = parts[0]
  const difficulty = parts[parts.length - 1]
  if (mode === 'endless') {
    trackEvent('endless_end', { score, difficulty, league: parts.length > 2 ? parts[1] : undefined })
  } else if (mode === 'mascot') {
    trackEvent('mascot_end', { score, difficulty })
  }
}

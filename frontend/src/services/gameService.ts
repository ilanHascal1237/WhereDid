import axios from 'axios'
import {
  Player,
  DailyChallenge,
  Difficulty,
  League,
  EndlessRound,
  MascotRound,
  GuessResult,
  MascotGuessResult,
} from '../types'
import { getClientId } from './clientId' // analytics
import { resolveApiUrl } from './apiUrl'
import { CommunityStats, parseCommunityStats } from './communityStats'

// VITE_API_URL (see .env.example) is required in production builds; the
// build fails without it (vite.config.ts). Dev falls back to the local API.
export const API_BASE_URL = resolveApiUrl(import.meta.env.VITE_API_URL, import.meta.env.PROD)

const api = axios.create({
  baseURL: API_BASE_URL,
  // Fail fast instead of leaving players on a spinner if the API hangs.
  timeout: 15000,
  headers: {
    'Content-Type': 'application/json',
  },
})
// analytics: anonymous id on POSTs only (already preflighted, so no extra round trip)
api.defaults.headers.post['X-Client-ID'] = getClientId()

// The full college list is small (~260 schools) and only changes on the
// weekly ESPN sync, so it's fetched once per session and filtered
// client-side instead of hitting the backend on every keystroke.
export interface CollegeList {
  colleges: string[]
  aliases: Record<string, string>
}

let allCollegesPromise: Promise<CollegeList> | null = null

export const gameService = {
  /**
   * Get the daily challenge player (today unless a YYYY-MM-DD date is given).
   */
  getTodaysChallenge: async (
    difficulty: Difficulty,
    opts: { date?: string } = {}
  ): Promise<DailyChallenge> => {
    const response = await api.get('/game/daily-challenge', {
      params: {
        difficulty,
        ...(opts.date ? { date: opts.date } : {}),
      },
    })
    return response.data
  },

  /**
   * How many people played today's Daily (the server's today) and how many
   * solved it. Asks for no date on purpose: the server decides which day it
   * is, so a board on a day the server doesn't serve yet (clock skew around
   * the rollover) gets the server's day back instead of a 400; callers
   * compare `date` with the board's. Null if the response isn't the
   * expected shape or there's nothing to show yet (the server nulls the
   * counts below its minimum of 10 players).
   */
  getDailyStats: async (): Promise<CommunityStats | null> => {
    const response = await api.get('/game/daily-stats')
    return parseCommunityStats(response.data)
  },

  /**
   * The server's game date (YYYY-MM-DD in GAME_TZ), from /ready. Also read
   * from a 503 (not ready yet): the date doesn't depend on the database.
   * Null when the response has no usable date.
   */
  getGameDate: async (): Promise<string | null> => {
    const response = await api.get('/ready', {
      validateStatus: (status) => status === 200 || status === 503,
    })
    const date = response.data?.gameDate
    return typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : null
  },

  /**
   * Get hints for the current player based on difficulty
   */
  getHints: async (playerId: string, difficulty: string): Promise<string[]> => {
    const response = await api.get(`/game/hints/${playerId}`, {
      params: { difficulty },
    })
    return response.data.hints
  },

  /**
   * Submit a guess for the current player, with the round's token (the API
   * rejects a guess without one). The response carries the updated token,
   * the outcome and (once the round is won or lost) the revealed player.
   */
  submitGuess: async (
    playerId: string,
    guessedCollege: string,
    difficulty: string,
    roundToken: string
  ): Promise<GuessResult> => {
    const response = await api.post('/game/guess', {
      player_id: playerId,
      guessed_college: guessedCollege,
      difficulty,
      round_token: roundToken,
    })
    return response.data
  },

  /**
   * Reveal a player's college once the round is over. The API requires the
   * finished round's token; the final guess response normally includes the
   * answer already, so this is only a fallback.
   */
  revealAnswer: async (playerId: string, roundToken: string): Promise<Player> => {
    const response = await api.get(`/game/reveal/${playerId}`, {
      params: { round_token: roundToken },
    })
    return response.data
  },

  /**
   * Get a random player for endless mode, skipping ids already seen
   */
  getEndlessPlayer: async (
    league: League,
    difficulty: Difficulty,
    exclude: string[]
  ): Promise<EndlessRound> => {
    const response = await api.get('/game/endless/next', {
      params: {
        difficulty,
        ...(league !== 'all' ? { league } : {}),
        ...(exclude.length ? { exclude: exclude.join(',') } : {}),
      },
    })
    return response.data
  },

  /**
   * Get a random college mascot to identify
   */
  getMascotRound: async (difficulty: Difficulty, exclude: string[]): Promise<MascotRound> => {
    const response = await api.get('/game/mascot/next', {
      params: { difficulty, ...(exclude.length ? { exclude: exclude.join(',') } : {}) },
    })
    return response.data
  },

  /**
   * Guess which school a mascot belongs to (an empty guess is a skip), with
   * the round's token. The answer is always revealed.
   */
  submitMascotGuess: async (
    collegeId: string,
    guessedCollege: string,
    difficulty: Difficulty,
    roundToken: string
  ): Promise<MascotGuessResult> => {
    const response = await api.post('/game/mascot/guess', {
      college_id: collegeId,
      guessed_college: guessedCollege,
      difficulty,
      round_token: roundToken,
    })
    return response.data
  },

  /**
   * Search for players by name (for autocomplete)
   */
  searchPlayers: async (query: string): Promise<Player[]> => {
    const response = await api.get('/players/search', {
      params: { q: query },
    })
    return response.data.players
  },

  /**
   * Get player details by ID
   */
  getPlayerById: async (playerId: string): Promise<Player> => {
    const response = await api.get(`/players/${playerId}`)
    return response.data
  },

  /**
   * Get college suggestions for type-ahead. Returns { colleges: string[] }
   */
  getColleges: async (query: string): Promise<string[]> => {
    const response = await api.get('/players/colleges', {
      params: query ? { q: query } : {},
    })
    return response.data.colleges || []
  },

  /**
   * Full list of colleges, fetched once and cached in memory for the
   * session so type-ahead can filter client-side with no per-keystroke
   * requests. `aliases` maps other accepted names to a listed college
   * ({ Mississippi: 'Ole Miss' }). Retries on next call if the first
   * attempt failed.
   */
  getAllColleges: (): Promise<CollegeList> => {
    if (!allCollegesPromise) {
      allCollegesPromise = api
        .get('/players/colleges')
        .then((response) => ({
          colleges: response.data.colleges || [],
          aliases: response.data.aliases || {},
        }))
        .catch((err) => {
          allCollegesPromise = null
          throw err
        })
    }
    return allCollegesPromise
  },
}

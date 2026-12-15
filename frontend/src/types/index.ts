export type Difficulty = 'easy' | 'medium' | 'hard'

export type League = 'all' | 'NBA' | 'NFL'

export interface Player {
  id: string
  name: string
  // Public player shape. Nothing here may reveal the college until the
  // round ends (see the reveal-only fields below).
  league?: 'NBA' | 'NFL'
  imageUrl?: string
  // Optional on every payload (newer API). None reveal the college.
  team?: string
  position?: string
  jersey?: string
  tier?: PlayerTier
  // Only present once the answer is revealed
  college?: string
  collegeLogo?: string
  // Optional reveal-only extras (newer API)
  experience?: number
  popularity?: number // 0-100
  notable?: boolean
  fameReasons?: string[]
  // Not in the API yet; ResultTicket keeps a "Class of {year}" slot for it.
  classYear?: number | string
}

export type PlayerTier = 'star' | 'starter' | 'role' | 'deep'

// Result of one guess. 'close' (e.g. right conference) is reserved for when
// the API reports it; today every miss is 'wrong'.
export type GuessOutcome = 'correct' | 'close' | 'wrong'

export interface GameState {
  currentPlayer: Player | null
  difficulty: Difficulty
  guesses: string[]
  maxGuesses: number
  gameStatus: 'playing' | 'won' | 'lost'
  hints: string[]
  // Per-guess outcome, parallel to `guesses`. Optional: games saved before
  // this existed don't have it, and are treated as all-wrong except a final
  // winning guess.
  guessOutcomes?: GuessOutcome[]
  // How many hints the player chose to reveal (hints are hidden until
  // asked for). Optional: games saved before this existed load as 0.
  hintsRevealed?: number
  // Canonical "YYYY-MM-DD" date this challenge belongs to, as returned by the
  // backend's /game/daily-challenge `date` field. Null until a challenge has
  // been loaded. This is the source of truth for daily persistence/streak
  // logic — never the browser's locally-computed date, which can disagree
  // with the server's when client and server are in different timezones.
  date: string | null
  // Signed round state from the API, sent back with every guess. Optional:
  // games saved before round tokens existed don't have one.
  roundToken?: string | null
}

// Round state as the server sees it, returned by every tokened guess.
export type RoundOutcome = 'playing' | 'won' | 'lost'

export interface DailyChallenge {
  date: string
  player: Player
  difficulty: Difficulty
  maxGuesses: number
  // Newer API only (absent on an older backend)
  roundToken?: string
  timeZone?: string
  // ISO instant of the next daily rollover
  nextResetAt?: string
}

export interface EndlessRound {
  player: Player
  hints: string[]
  roundToken?: string
}

export interface GuessResult {
  correct: boolean
  message: string
  // Present on a correct guess, and once the round is over when a token was sent
  player?: Player | null
  close?: boolean
  // Present when the guess carried a round token
  roundToken?: string | null
  outcome?: RoundOutcome | null
  guessesUsed?: number | null
  maxGuesses?: number | null
}

export interface MascotCollege {
  id: string
  mascot: string
  // Only present once the answer is revealed
  college?: string
  logo?: string
}

export interface MascotRound {
  college: MascotCollege
  hints: string[]
  roundToken?: string
}

export interface MascotGuessResult {
  correct: boolean
  college: MascotCollege
  roundToken?: string
  outcome?: RoundOutcome
}

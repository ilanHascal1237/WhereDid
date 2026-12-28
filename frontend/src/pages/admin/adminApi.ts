import { API_BASE_URL } from '../../services/gameService'

const TOKEN_KEY = 'wheredid:admin-token'

export const tokenStore = {
  get: (): string => {
    try {
      return window.sessionStorage.getItem(TOKEN_KEY) || ''
    } catch {
      return ''
    }
  },
  set: (token: string) => {
    try {
      window.sessionStorage.setItem(TOKEN_KEY, token)
    } catch {
      // token just won't survive a reload
    }
  },
  clear: () => {
    try {
      window.sessionStorage.removeItem(TOKEN_KEY)
    } catch {
      // ignore
    }
  },
}

export class AdminApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

type Params = Record<string, string | number | boolean | undefined | null>

export async function adminGet<T>(path: string, token: string, params: Params = {}): Promise<T> {
  const qs = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') qs.set(k, String(v))
  })
  const url = `${API_BASE_URL}/admin${path}${qs.toString() ? `?${qs}` : ''}`
  let res: Response
  try {
    res = await fetch(url, { headers: { Authorization: `Bearer ${token}` } })
  } catch {
    throw new AdminApiError(0, 'Network error: is the API awake? Free instances can take ~30-50 s to start.')
  }
  if (!res.ok) {
    let detail = res.statusText
    try {
      detail = (await res.json()).detail || detail
    } catch {
      // non-JSON error body
    }
    throw new AdminApiError(res.status, detail)
  }
  return res.json() as Promise<T>
}

// ---------------------------------------------------------------------------
// Response types (mirror backend/app/routes/admin.py)
// ---------------------------------------------------------------------------

export interface LatencySummary {
  p50: number | null
  p95: number | null
  p99: number | null
  max: number | null
  avg: number | null
}

export interface Totals {
  window: string
  requests: number
  errors: number
  error_rate: number
  latency_ms: LatencySummary
}

export interface SeriesPoint {
  t: number
  requests: number
  errors: number
  avg_ms: number | null
  max_ms: number | null
}

export interface RouteRow {
  route: string
  method: string
  path: string
  requests: number
  errors: number
  client_errors: number
  error_rate: number
  rpm: number
  latency_ms: LatencySummary
  sampled: boolean
  total_requests: number
  last_seen: number
}

export interface MetricsResponse {
  window: string
  totals: Totals
  routes: RouteRow[]
  series: SeriesPoint[]
}

export interface JobSummary {
  at: number
  duration_ms: number
  ok: boolean
  error: string | null
  trace_id: string
}

export interface Overview {
  status: 'ok' | 'degraded'
  now: number
  started_at: number
  uptime_s: number
  version: string
  commit: string | null
  python: string
  memory_rss_mb: number | null
  db: { ok: boolean; latency_ms?: number; error?: string }
  espn: {
    last_synced_at?: string | null
    players?: Record<string, number>
    total_players?: number
    error?: string
    last_run: JobSummary | null
  }
  requests: { last_5m: Totals; last_1h: Totals; series_60m: SeriesPoint[]; series_24h: SeriesPoint[] }
  buffers: Record<string, { size: number; capacity: number }>
  recent_errors: number
  analytics: { written: number; dropped: number; failed: number; pending: number; enabled: boolean; last_error: string | null; storage_full: boolean }
  otel: { configured: boolean; enabled: boolean; error: string | null; exported: number }
}

export interface LogEntry {
  seq: number
  ts: number
  level: string
  levelno: number
  logger: string
  msg: string
  request_id: string | null
  trace_id: string | null
  exc: string | null
  extra: Record<string, unknown>
}

export interface LogsResponse {
  buffer: string
  last_seq: number
  capacity: number
  items: LogEntry[]
}

export interface SpanData {
  span_id: string
  parent_id: string | null
  name: string
  start_ms: number
  duration_ms: number
  attrs: Record<string, string | number | boolean>
  error: string | null
}

export interface TraceSummary {
  /** In-memory traces only. */
  seq?: number
  /** True for a trace read back from MongoDB (errors, slow requests and jobs). */
  saved?: boolean
  /** Why a saved trace was kept. */
  reason?: 'error' | 'slow' | 'job'
  trace_id: string
  name: string
  kind: string
  request_id: string | null
  start: number
  duration_ms: number
  status: number | null
  error: string | null
  span_count: number
  dropped_spans: number
  error_spans: number
}

export interface TraceDetail extends TraceSummary {
  spans: SpanData[]
}

export interface SavedTracesStatus {
  enabled: boolean
  written: number
  dropped: number
  failed: number
  pending: number
  last_error: string | null
  ttl_days: number
  slow_ms: number
}

export interface TracesResponse {
  items: TraceSummary[]
  saved: boolean
  /** In-memory view only. */
  capacity?: number
  size?: number
  persist: SavedTracesStatus
  next_before: number | null
  jobs: Record<string, JobSummary | null>
}

export interface DayRow {
  date: string
  active: number
  active_by_mode: Record<Mode, number>
  plays: Record<Mode, number>
  daily_starts: number
  guesses: number
  daily_wins: number
  daily_finishes: number
  win_rate: number | null
}

export type Mode = 'daily' | 'endless' | 'mascot'

export interface GuessCount {
  guess: string
  n: number
}

export interface ScoreBlock {
  games: number
  mean: number | null
  max: number | null
  buckets: { score: number; n: number }[]
}

export interface Analytics {
  range: { from: string; to: string; days: number }
  days: DayRow[]
  totals: {
    active_sum: number
    plays: Record<Mode, number>
    daily_finishes: number
    daily_wins: number
    guesses: number
    daily_win_rate: number | null
  }
  guess_distribution: Record<string, number>
  hardest_dailies: {
    date: string
    wins: number
    plays: number
    win_rate: number
    player: { name: string; league: string; college: string; tier: string | null } | null
    top_wrong: GuessCount[]
  }[]
  wrong_guesses: Record<'all' | Mode, GuessCount[]>
  scores: { endless: ScoreBlock; mascot: ScoreBlock }
  tiers: {
    available: boolean
    guesses: { tier: string; guesses: number; correct: number; accuracy: number | null }[]
    players: { tier: string; players: number }[]
  }
}

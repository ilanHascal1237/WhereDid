/** What the Overview tab works out from the API's numbers (no React here, so it's easy to test). */
import type { DayRow, Overview, SeriesPoint } from './adminApi'
import { fmtNum, fmtPct, fmtTime } from './hooks'

const DAY_S = 86400
// The server re-syncs rosters once they're 7 days old and checks every 6 h
// (SYNC_MAX_AGE in backend/app/services/espn.py), so 8 days means it's stuck.
const SYNC_EVERY_S = 7 * DAY_S
const SYNC_OVERDUE_S = 8 * DAY_S

export const hhmm = (t: number) => fmtTime(t).slice(0, 5)
/** One decimal below 10, where rounding would hide the difference. */
export const fmtAvg = (v: number) => (v < 10 ? String(Math.round(v * 10) / 10) : fmtNum(Math.round(v)))
export const plural = (n: number, one: string) => `${fmtNum(n)} ${one}${n === 1 ? '' : 's'}`

/** When rosters last synced (epoch seconds), and when the next sync is due. */
export const rosterSync = (o: Overview) => {
  const at = o.espn.last_synced_at ? Date.parse(o.espn.last_synced_at) / 1000 : null
  const age = at === null ? null : o.now - at
  return {
    at,
    overdue: age !== null && age > SYNC_OVERDUE_S,
    next: age !== null && age < SYNC_EVERY_S ? `weekly, next in ${plural(Math.ceil((SYNC_EVERY_S - age) / DAY_S), 'day')}` : 'weekly, due now',
  }
}

/** Everything the owner should look at, in plain words. Empty means all is well. */
export const findProblems = (o: Overview): string[] => {
  const out: string[] = []
  if (!o.db.ok) out.push(`Database: ${o.db.error ?? 'not answering'}`)
  if (o.requests.last_1h.error_rate > 0.01) out.push(`${fmtPct(o.requests.last_1h.error_rate)} of requests failed in the last hour`)
  if (o.recent_errors) out.push(`${plural(o.recent_errors, 'error')} in the logs`)
  if (o.espn.last_run && !o.espn.last_run.ok) out.push('The last ESPN roster sync failed')
  else if (rosterSync(o).overdue) out.push('The weekly ESPN roster sync is overdue')
  const lost = o.analytics.failed + o.analytics.dropped
  if (o.analytics.storage_full) out.push('Analytics storage is full, so new events are being dropped')
  else if (lost) out.push(`${plural(lost, 'analytics event')} lost since the restart, so player numbers may be low`)
  if (o.otel.error) out.push(`OpenTelemetry export: ${o.otel.error}`)
  return out
}

/** Average of the 7 days before the last one (today, which isn't over yet). */
export const weekAverage = (days: DayRow[], get: (d: DayRow) => number): number | null => {
  const week = days.slice(-8, -1)
  return week.length ? week.reduce((s, d) => s + get(d), 0) / week.length : null
}

/**
 * Chart values for a traffic series. Buckets from before the server started
 * are null, because no data isn't the same as zero requests.
 */
export const sinceStart = (points: SeriesPoint[], startedAt: number) => {
  const step = points.length > 1 ? points[1].t - points[0].t : 60
  const first = points.findIndex((p) => p.t + step > startedAt)
  const pick = (get: (p: SeriesPoint) => number | null) => points.map((p, i) => (first < 0 || i < first ? null : get(p)))
  return {
    labels: points.map((p) => hhmm(p.t)),
    requests: pick((p) => p.requests),
    latency: pick((p) => p.avg_ms),
    marker: first > 0 ? { index: first, label: `Restarted ${hhmm(startedAt)}` } : undefined,
  }
}

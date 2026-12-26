import { describe, expect, it } from 'vitest'
import type { DayRow, Overview, SeriesPoint } from './adminApi'
import { findProblems, fmtAvg, rosterSync, sinceStart, weekAverage } from './overviewData'

const NOW = 1_800_000_000
const DAY = 86400
const syncedDaysAgo = (d: number) => new Date((NOW - d * DAY) * 1000).toISOString()

const totals = (error_rate = 0) => ({
  window: '1h',
  requests: 100,
  errors: 0,
  error_rate,
  latency_ms: { p50: 1, p95: 2, p99: 3, max: 4, avg: 1 },
})

const healthy = (): Overview => ({
  status: 'ok',
  now: NOW,
  started_at: NOW - 1800,
  uptime_s: 1800,
  version: '0.1.0',
  commit: null,
  python: '3',
  memory_rss_mb: 70,
  db: { ok: true, latency_ms: 2 },
  espn: { last_synced_at: syncedDaysAgo(3), players: { NBA: 1 }, total_players: 1, last_run: null },
  requests: { last_5m: totals(), last_1h: totals(), series_60m: [], series_24h: [] },
  buffers: {},
  recent_errors: 0,
  analytics: { written: 5, dropped: 0, failed: 0, pending: 0, enabled: true, last_error: null, storage_full: false },
  otel: { configured: false, enabled: false, error: null, exported: 0 },
})

describe('findProblems', () => {
  it('finds nothing on a healthy server', () => {
    expect(findProblems(healthy())).toEqual([])
  })

  it('names each problem', () => {
    const o = healthy()
    o.db = { ok: false, error: 'ping timed out' }
    o.requests.last_1h = totals(0.05)
    o.recent_errors = 1
    o.analytics.dropped = 2
    o.analytics.failed = 1
    expect(findProblems(o)).toEqual([
      'Database: ping timed out',
      '5.0% of requests failed in the last hour',
      '1 error in the logs',
      '3 analytics events lost since the restart, so player numbers may be low',
    ])
  })

  it('reports full analytics storage', () => {
    const o = healthy()
    o.analytics.storage_full = true
    expect(findProblems(o)).toEqual(['Analytics storage is full, so new events are being dropped'])
  })

  it('reports a sync that failed or is overdue, but not one that is just due', () => {
    const o = healthy()
    o.espn.last_synced_at = syncedDaysAgo(7.5)
    expect(findProblems(o)).toEqual([])
    o.espn.last_synced_at = syncedDaysAgo(8.5)
    expect(findProblems(o)).toEqual(['The weekly ESPN roster sync is overdue'])
    o.espn.last_run = { at: NOW, duration_ms: 1, ok: false, error: 'x', trace_id: 't' }
    expect(findProblems(o)).toEqual(['The last ESPN roster sync failed'])
  })
})

describe('rosterSync', () => {
  it('says when the next weekly sync is due', () => {
    const o = healthy()
    expect(rosterSync(o).next).toBe('weekly, next in 4 days')
    o.espn.last_synced_at = syncedDaysAgo(6.5)
    expect(rosterSync(o).next).toBe('weekly, next in 1 day')
    o.espn.last_synced_at = null
    expect(rosterSync(o)).toEqual({ at: null, overdue: false, next: 'weekly, due now' })
  })
})

describe('weekAverage', () => {
  const day = (active: number) => ({ active }) as DayRow

  it('averages the 7 days before today', () => {
    const days = [99, 1, 2, 3, 4, 5, 6, 7, 500].map(day)
    expect(weekAverage(days, (d) => d.active)).toBe(4)
  })

  it('is null when there is no earlier day', () => {
    expect(weekAverage([day(3)], (d) => d.active)).toBeNull()
    expect(weekAverage([], (d) => d.active)).toBeNull()
  })

  it('keeps a decimal only for small averages', () => {
    expect([0.29, 7.57, 13.7].map(fmtAvg)).toEqual(['0.3', '7.6', '14'])
  })
})

describe('sinceStart', () => {
  const points: SeriesPoint[] = [0, 60, 120, 180].map((s) => ({
    t: NOW + s,
    requests: s === 180 ? 0 : 5,
    errors: 0,
    avg_ms: s === 180 ? null : 2,
    max_ms: 2,
  }))

  it('blanks the buckets from before the server started and marks the restart', () => {
    const s = sinceStart(points, NOW + 90)
    expect(s.requests).toEqual([null, 5, 5, 0])
    expect(s.latency).toEqual([null, 2, 2, null])
    expect(s.marker?.index).toBe(1)
    expect(s.marker?.label).toMatch(/^Restarted \d\d:\d\d$/)
  })

  it('has no marker when the server was up the whole time', () => {
    const s = sinceStart(points, NOW - DAY)
    expect(s.requests).toEqual([5, 5, 5, 0])
    expect(s.marker).toBeUndefined()
  })
})

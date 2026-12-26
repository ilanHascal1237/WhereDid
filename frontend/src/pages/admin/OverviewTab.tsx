import React, { useState } from 'react'
import { Analytics, Overview, SeriesPoint, adminGet } from './adminApi'
import type { TabProps } from './AdminPage'
import { BarChart, HBarList, LineChart } from './charts'
import { fmtAgo, fmtDuration, fmtMs, fmtNum, fmtPct, fmtTime, usePolling } from './hooks'

const DAY_S = 86400
// The server re-syncs rosters once they're 7 days old and checks every 6 h
// (SYNC_MAX_AGE in backend/app/services/espn.py), so 8 days means it's stuck.
const SYNC_EVERY_S = 7 * DAY_S
const SYNC_OVERDUE_S = 8 * DAY_S

const hhmm = (t: number) => fmtTime(t).slice(0, 5)
const fmtAvg = (v: number) => (v < 10 ? String(Math.round(v * 10) / 10) : fmtNum(Math.round(v)))
const plural = (n: number, one: string) => `${fmtNum(n)} ${one}${n === 1 ? '' : 's'}`

const findProblems = (o: Overview, syncAge: number | null) => {
  const out: string[] = []
  if (!o.db.ok) out.push(`Database: ${o.db.error ?? 'not answering'}`)
  if (o.requests.last_1h.error_rate > 0.01) out.push(`${fmtPct(o.requests.last_1h.error_rate)} of requests failed in the last hour`)
  if (o.recent_errors) out.push(`${plural(o.recent_errors, 'error')} in the logs`)
  if (o.espn.last_run && !o.espn.last_run.ok) out.push('The last ESPN roster sync failed')
  else if (syncAge !== null && syncAge > SYNC_OVERDUE_S) out.push('The weekly ESPN roster sync is overdue')
  if (o.analytics.failed || o.analytics.dropped)
    out.push(`${plural(o.analytics.failed + o.analytics.dropped, 'analytics event')} lost, so player numbers may be low`)
  if (o.otel.error) out.push(`OpenTelemetry export: ${o.otel.error}`)
  return out
}

/** Buckets from before the server started hold no data, which isn't the same as zero. */
const sinceStart = (points: SeriesPoint[], startedAt: number) => {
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

const Tile: React.FC<{ label: string; value: string; note?: string }> = ({ label, value, note }) => (
  <div className="admin-stat">
    <span className="admin-stat-label">{label}</span>
    <span className="admin-stat-value">{value}</span>
    {note && <span className="admin-stat-note">{note}</span>}
  </div>
)

const OverviewTab: React.FC<TabProps> = ({ token, onAuthError, openTrace, openLogs }) => {
  const [span, setSpan] = useState<'1h' | '24h'>('1h')
  const ov = usePolling(() => adminGet<Overview>('/overview', token), [token], 15000, onAuthError)
  const an = usePolling(() => adminGet<Analytics>('/analytics', token, { days: 14 }), [token], 120000, onAuthError)
  const td = usePolling(() => adminGet<Analytics>('/analytics', token, { days: 1 }), [token], 120000, onAuthError)

  if (ov.loading && !ov.data) return <p className="admin-empty">Loading…</p>
  if (ov.error && !ov.data) return <p className="admin-error">{ov.error}</p>
  const o = ov.data as Overview

  const synced = o.espn.last_synced_at ? Date.parse(o.espn.last_synced_at) / 1000 : null
  const syncAge = synced === null ? null : o.now - synced
  const problems = findProblems(o, syncAge)
  const lastRun = o.espn.last_run

  const days = an.data?.days ?? []
  const today = days[days.length - 1]
  const week = days.slice(-8, -1)
  const weekAvg = (get: (d: (typeof days)[number]) => number) =>
    week.length ? `7-day average ${fmtAvg(week.reduce((s, d) => s + get(d), 0) / week.length)}` : undefined

  const dist = Object.entries(td.data?.guess_distribution ?? {})
  const distTotal = dist.reduce((s, [, n]) => s + n, 0)
  const traffic = sinceStart(span === '1h' ? o.requests.series_60m : o.requests.series_24h, o.started_at)
  const bucket = span === '1h' ? 'per minute' : 'per 30 min'

  return (
    <div className="admin-stack">
      {ov.error && <p className="admin-error">Refresh failed: {ov.error}</p>}
      <section className={`admin-card ov-status ${problems.length ? 'is-bad' : ''}`}>
        <h2>
          <span aria-hidden="true">{problems.length ? '▲' : '●'}</span>{' '}
          {problems.length ? `${plural(problems.length, 'thing')} to look at` : 'Everything is working'}
        </h2>
        {problems.length > 0 && (
          <ul className="ov-problems">
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        )}
        <dl className="ov-facts">
          <div>
            <dt>Database</dt>
            <dd>
              {o.db.ok ? 'Connected' : 'Down'}
              {o.db.ok && <small>answers in {fmtMs(o.db.latency_ms)}</small>}
            </dd>
          </div>
          <div>
            <dt>Failed requests</dt>
            <dd>
              {fmtPct(o.requests.last_1h.error_rate)}
              <small>last hour</small>
            </dd>
          </div>
          <div>
            <dt>Errors in logs</dt>
            <dd>
              {fmtNum(o.recent_errors)}
              <small>
                {o.recent_errors ? (
                  <button type="button" className="admin-link" onClick={() => openLogs({ level: 'ERROR' })}>
                    view errors
                  </button>
                ) : (
                  'since restart'
                )}
              </small>
            </dd>
          </div>
          <div>
            <dt>Server up for</dt>
            <dd>
              {fmtDuration(o.uptime_s)}
              <small>since {hhmm(o.started_at)}</small>
            </dd>
          </div>
          <div>
            <dt>ESPN rosters</dt>
            <dd>
              {synced === null ? '—' : `Synced ${fmtAgo(synced)}`}
              <small>
                {lastRun ? (
                  <button type="button" className="admin-link" onClick={() => openTrace(lastRun.trace_id)}>
                    {lastRun.ok ? 'last run ok' : 'last run failed'}
                  </button>
                ) : syncAge !== null && syncAge < SYNC_EVERY_S ? (
                  `weekly, next in ${plural(Math.ceil((SYNC_EVERY_S - syncAge) / DAY_S), 'day')}`
                ) : (
                  'weekly, due now'
                )}
              </small>
            </dd>
          </div>
        </dl>
      </section>

      <section className="admin-card">
        <h2>Today so far</h2>
        {an.error && <p className="admin-error">{an.error}</p>}
        <div className="admin-stats ov-today">
          <Tile label="Active players" value={fmtNum(today?.active)} note={weekAvg((d) => d.active)} />
          <Tile label="Dailies finished" value={fmtNum(today?.daily_finishes)} note={weekAvg((d) => d.daily_finishes)} />
          <Tile label="Endless runs" value={fmtNum(today?.plays.endless)} note={weekAvg((d) => d.plays.endless)} />
          <Tile label="Mascot runs" value={fmtNum(today?.plays.mascot)} note={weekAvg((d) => d.plays.mascot)} />
        </div>
        <div className="admin-grid-2 ov-charts">
          <div>
            <h3>Active players · last 14 days</h3>
            <BarChart
              label="Daily active players over the last 14 days"
              data={days.map((d, i) => ({ label: i === days.length - 1 ? 'Today' : d.date.slice(5), value: d.active }))}
              highlight={days.length - 1}
            />
          </div>
          <div>
            <h3>
              Today's Daily{today && today.win_rate !== null ? <small> · {fmtPct(today.win_rate, 0)} won</small> : null}
            </h3>
            {td.error ? (
              <p className="admin-error">{td.error}</p>
            ) : (
              <HBarList
                empty="Nobody has finished today's Daily yet"
                rows={
                  distTotal
                    ? dist.map(([k, n]) => ({
                        label: k === 'X' ? 'Lost' : `${k} ${k === '1' ? 'guess' : 'guesses'}`,
                        value: n,
                        note: fmtPct(n / distTotal, 0),
                        color: k === 'X' ? 'var(--brick)' : undefined,
                      }))
                    : []
                }
              />
            )}
          </div>
        </div>
      </section>

      <section className="admin-card">
        <div className="admin-card-head">
          <h2>Server traffic</h2>
          <div className="admin-seg admin-seg-sm" role="group" aria-label="Time range">
            {(['1h', '24h'] as const).map((s) => (
              <button key={s} type="button" className={span === s ? 'active' : ''} aria-pressed={span === s} onClick={() => setSpan(s)}>
                {s === '1h' ? 'Last hour' : 'Last 24 h'}
              </button>
            ))}
          </div>
        </div>
        <div className="admin-grid-2">
          <div>
            <h3>
              Requests {bucket} <small>· {fmtNum(o.requests.last_5m.requests)} in the last 5 min</small>
            </h3>
            <LineChart
              label={`Requests ${bucket}`}
              labels={traffic.labels}
              marker={traffic.marker}
              height={150}
              series={[{ name: 'Requests', color: 'var(--gold)', values: traffic.requests }]}
            />
          </div>
          <div>
            <h3>
              Average response time <small>· 95% under {fmtMs(o.requests.last_1h.latency_ms.p95)} in the last hour</small>
            </h3>
            <LineChart
              label="Average response time"
              labels={traffic.labels}
              marker={traffic.marker}
              height={150}
              format={(v) => fmtMs(v)}
              series={[{ name: 'Average', color: 'var(--gold)', values: traffic.latency }]}
            />
          </div>
        </div>
      </section>

      <details className="admin-card ov-details">
        <summary>Server details</summary>
        <ul className="admin-kv">
          <li>
            <span>Version</span>
            <span>
              {o.version} · {o.commit ? <code>{o.commit.slice(0, 7)}</code> : 'commit unknown'} · Python {o.python}
            </span>
          </li>
          <li>
            <span>Memory</span>
            <span>{o.memory_rss_mb ? `${o.memory_rss_mb} MB` : '—'}</span>
          </li>
          <li>
            <span>Players in the database</span>
            <span>
              {o.espn.players
                ? `${fmtNum(o.espn.total_players)} · ${Object.entries(o.espn.players)
                    .map(([k, v]) => `${k} ${fmtNum(v)}`)
                    .join(' · ')}`
                : o.espn.error}
            </span>
          </li>
          <li>
            <span>Analytics events</span>
            <span>
              {o.analytics.enabled ? 'on' : 'off'} · {fmtNum(o.analytics.written)} written · {fmtNum(o.analytics.dropped)}{' '}
              dropped · {fmtNum(o.analytics.failed)} failed
              {o.analytics.last_error && <em> · {o.analytics.last_error}</em>}
            </span>
          </li>
          <li>
            <span>OpenTelemetry export</span>
            <span>
              {o.otel.enabled ? `on · ${fmtNum(o.otel.exported)} traces sent` : o.otel.configured ? 'configured, not running' : 'off'}
              {o.otel.error && <em> · {o.otel.error}</em>}
            </span>
          </li>
          {Object.entries(o.buffers).map(([name, b]) => (
            <li key={name}>
              <span>Buffer: {name}</span>
              <span>
                {fmtNum(b.size)} / {fmtNum(b.capacity)}
              </span>
            </li>
          ))}
        </ul>
        <p className="admin-note">Logs, traces and traffic charts start over when the server restarts. Player numbers don't.</p>
      </details>
    </div>
  )
}

export default OverviewTab

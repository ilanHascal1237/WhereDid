import React from 'react'
import { Analytics, Overview, adminGet } from './adminApi'
import type { TabProps } from './AdminPage'
import { Sparkline } from './charts'
import { fmtAgo, fmtDuration, fmtMs, fmtNum, fmtPct, fmtTime, usePolling } from './hooks'

const Stat: React.FC<{ label: string; value: React.ReactNode; note?: React.ReactNode; tone?: 'good' | 'bad' }> = ({
  label,
  value,
  note,
  tone,
}) => (
  <div className={`admin-stat ${tone ? `tone-${tone}` : ''}`}>
    <span className="admin-stat-label">{label}</span>
    <span className="admin-stat-value">{value}</span>
    {note && <span className="admin-stat-note">{note}</span>}
  </div>
)

const OverviewTab: React.FC<TabProps> = ({ token, onAuthError, openTrace, openLogs }) => {
  const ov = usePolling(() => adminGet<Overview>('/overview', token), [token], 15000, onAuthError)
  const an = usePolling(() => adminGet<Analytics>('/analytics', token), [token], 120000, onAuthError)

  if (ov.loading && !ov.data) return <p className="admin-empty">Loading…</p>
  if (ov.error && !ov.data) return <p className="admin-error">{ov.error}</p>
  const o = ov.data as Overview
  const days = an.data?.days.slice(-14) ?? []
  const today = days[days.length - 1]
  const s60 = o.requests.series_60m
  const s24 = o.requests.series_24h
  const lastRun = o.espn.last_run

  return (
    <div className="admin-stack">
      {ov.error && <p className="admin-error">Refresh failed: {ov.error}</p>}
      <section className="admin-card">
        <h2>Health</h2>
        <div className="admin-stats">
          <Stat
            label="Status"
            value={o.status === 'ok' ? '● Healthy' : '▲ Degraded'}
            tone={o.status === 'ok' ? 'good' : 'bad'}
            note={o.db.ok ? `DB ping ${fmtMs(o.db.latency_ms)}` : `DB: ${o.db.error}`}
          />
          <Stat label="Uptime" value={fmtDuration(o.uptime_s)} note={`since ${fmtTime(o.started_at)}`} />
          <Stat
            label="Version"
            value={o.version}
            note={o.commit ? <code>{o.commit.slice(0, 7)}</code> : 'commit unknown'}
          />
          <Stat label="Memory" value={o.memory_rss_mb ? `${o.memory_rss_mb} MB` : '—'} note={`Python ${o.python}`} />
          <Stat
            label="Players in DB"
            value={fmtNum(o.espn.total_players)}
            note={
              o.espn.players
                ? Object.entries(o.espn.players)
                    .map(([k, v]) => `${k} ${v}`)
                    .join(' · ')
                : o.espn.error
            }
          />
          <Stat
            label="Last ESPN sync"
            value={o.espn.last_synced_at ? fmtAgo(Date.parse(o.espn.last_synced_at) / 1000) : '—'}
            tone={lastRun && !lastRun.ok ? 'bad' : undefined}
            note={
              lastRun ? (
                <button type="button" className="admin-link" onClick={() => openTrace(lastRun.trace_id)}>
                  {lastRun.ok ? 'last run ok' : 'last run failed'} · {fmtMs(lastRun.duration_ms)}
                </button>
              ) : (
                'no sync since restart'
              )
            }
          />
        </div>
      </section>

      <section className="admin-card">
        <h2>Right now</h2>
        <div className="admin-stats">
          <Stat label="Requests (5 min)" value={fmtNum(o.requests.last_5m.requests)} />
          <Stat
            label="5xx rate (1 h)"
            value={fmtPct(o.requests.last_1h.error_rate)}
            tone={o.requests.last_1h.error_rate > 0.01 ? 'bad' : undefined}
          />
          <Stat label="p95 latency (1 h)" value={fmtMs(o.requests.last_1h.latency_ms.p95)} />
          <Stat
            label="Errors in log buffer"
            value={fmtNum(o.recent_errors)}
            tone={o.recent_errors ? 'bad' : undefined}
            note={
              <button type="button" className="admin-link" onClick={() => openLogs({ level: 'ERROR' })}>
                view errors
              </button>
            }
          />
          <Stat label="Active players today" value={today ? fmtNum(today.active) : '—'} />
          <Stat
            label="Dailies finished today"
            value={today ? fmtNum(today.daily_finishes) : '—'}
            note={today?.win_rate !== null && today ? `${fmtPct(today.win_rate, 0)} won` : undefined}
          />
        </div>
      </section>

      <section className="admin-card admin-grid-2">
        <div>
          <h3>Requests per minute · last hour</h3>
          <Sparkline
            label="Requests per minute over the last hour"
            values={s60.map((p) => p.requests)}
            labels={s60.map((p) => fmtTime(p.t))}
          />
        </div>
        <div>
          <h3>Avg latency · last hour</h3>
          <Sparkline
            label="Average latency per minute over the last hour"
            values={s60.map((p) => p.avg_ms)}
            labels={s60.map((p) => fmtTime(p.t))}
            format={(v) => fmtMs(v)}
          />
        </div>
        <div>
          <h3>Requests per 30 min · last 24 h</h3>
          <Sparkline
            label="Requests per 30 minutes over the last day"
            values={s24.map((p) => p.requests)}
            labels={s24.map((p) => fmtTime(p.t))}
          />
        </div>
        <div>
          <h3>Active players · last 14 days</h3>
          {an.error ? (
            <p className="admin-error">{an.error}</p>
          ) : (
            <Sparkline
              label="Daily active players over the last 14 days"
              values={days.map((d) => d.active)}
              labels={days.map((d) => d.date)}
            />
          )}
        </div>
      </section>

      <section className="admin-card">
        <h2>Pipelines</h2>
        <ul className="admin-kv">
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
        <p className="admin-note">In-memory logs, traces and metrics reset when the server restarts or sleeps.</p>
      </section>
    </div>
  )
}

export default OverviewTab

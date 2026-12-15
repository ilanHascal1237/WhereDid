import React, { useState } from 'react'
import { MetricsResponse, RouteRow, adminGet } from './adminApi'
import type { TabProps } from './AdminPage'
import { LineChart } from './charts'
import { fmtAgo, fmtMs, fmtNum, fmtPct, fmtTime, usePolling } from './hooks'

type Window = '5m' | '1h' | '24h'
type SortKey = 'requests' | 'p95' | 'error_rate' | 'route'

const SERIES_FOR: Record<Window, { minutes: number; bucket: number }> = {
  '5m': { minutes: 30, bucket: 1 },
  '1h': { minutes: 60, bucket: 1 },
  '24h': { minutes: 1440, bucket: 30 },
}

const sorters: Record<SortKey, (a: RouteRow, b: RouteRow) => number> = {
  requests: (a, b) => b.requests - a.requests,
  p95: (a, b) => (b.latency_ms.p95 ?? -1) - (a.latency_ms.p95 ?? -1),
  error_rate: (a, b) => b.error_rate - a.error_rate || b.errors - a.errors,
  route: (a, b) => a.path.localeCompare(b.path),
}

const RequestsTab: React.FC<TabProps> = ({ token, onAuthError, openLogs }) => {
  const [win, setWin] = useState<Window>('1h')
  const [sort, setSort] = useState<SortKey>('requests')
  const { data, error, loading } = usePolling(
    () => adminGet<MetricsResponse>('/metrics', token, { window: win, ...SERIES_FOR[win] }),
    [token, win],
    15000,
    onAuthError
  )

  const header = (key: SortKey, label: string, num = true) => (
    <th className={num ? 'num' : ''} aria-sort={sort === key ? 'descending' : undefined}>
      <button type="button" className="admin-th-btn" onClick={() => setSort(key)}>
        {label}
        {sort === key ? ' ▾' : ''}
      </button>
    </th>
  )

  return (
    <div className="admin-stack">
      <div className="admin-toolbar">
        <div className="admin-seg" role="group" aria-label="Window">
          {(['5m', '1h', '24h'] as Window[]).map((w) => (
            <button key={w} className={win === w ? 'active' : ''} onClick={() => setWin(w)}>
              {w}
            </button>
          ))}
        </div>
      </div>
      {loading && !data && <p className="admin-empty">Loading…</p>}
      {error && <p className="admin-error">{error}</p>}
      {data && (
        <>
          <section className="admin-card">
            <div className="admin-stats">
              <div className="admin-stat">
                <span className="admin-stat-label">Requests</span>
                <span className="admin-stat-value">{fmtNum(data.totals.requests)}</span>
              </div>
              <div className={`admin-stat ${data.totals.error_rate > 0.01 ? 'tone-bad' : ''}`}>
                <span className="admin-stat-label">5xx rate</span>
                <span className="admin-stat-value">{fmtPct(data.totals.error_rate, 2)}</span>
                <span className="admin-stat-note">{fmtNum(data.totals.errors)} errors</span>
              </div>
              <div className="admin-stat">
                <span className="admin-stat-label">p50 / p95</span>
                <span className="admin-stat-value">
                  {fmtMs(data.totals.latency_ms.p50)} / {fmtMs(data.totals.latency_ms.p95)}
                </span>
              </div>
              <div className="admin-stat">
                <span className="admin-stat-label">p99 / max</span>
                <span className="admin-stat-value">
                  {fmtMs(data.totals.latency_ms.p99)} / {fmtMs(data.totals.latency_ms.max)}
                </span>
              </div>
            </div>
          </section>
          <section className="admin-card admin-grid-2">
            <div>
              <h3>Requests</h3>
              <LineChart
                label="Requests per bucket"
                height={150}
                labels={data.series.map((p) => fmtTime(p.t).slice(0, 5))}
                series={[{ name: 'Requests', color: 'var(--gold)', values: data.series.map((p) => p.requests) }]}
              />
            </div>
            <div>
              <h3>Average latency</h3>
              <LineChart
                label="Average latency per bucket"
                height={150}
                labels={data.series.map((p) => fmtTime(p.t).slice(0, 5))}
                format={(v) => fmtMs(v)}
                series={[{ name: 'Avg latency', color: 'var(--gold)', values: data.series.map((p) => p.avg_ms) }]}
              />
            </div>
          </section>
          <section className="admin-card">
            <h3>Routes · last {win}</h3>
            {data.routes.length === 0 ? (
              <p className="admin-empty">No requests yet since the server started.</p>
            ) : (
              <div className="admin-table-wrap">
                <table className="admin-table">
                  <thead>
                    <tr>
                      {header('route', 'Route', false)}
                      {header('requests', 'Reqs')}
                      <th className="num">RPM</th>
                      {header('error_rate', '5xx')}
                      <th className="num">4xx</th>
                      <th className="num">p50</th>
                      {header('p95', 'p95')}
                      <th className="num">p99</th>
                      <th className="num">Last</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...data.routes].sort(sorters[sort]).map((r) => (
                      <tr key={r.route} className={r.errors ? 'row-bad' : ''}>
                        <td>
                          <code className="method">{r.method}</code> <code>{r.path}</code>
                          {r.sampled && <small title="Only the most recent 1,024 requests are kept per route"> sampled</small>}
                        </td>
                        <td className="num">{fmtNum(r.requests)}</td>
                        <td className="num">{r.rpm}</td>
                        <td className="num">
                          {r.errors ? (
                            <button type="button" className="admin-link" onClick={() => openLogs({ level: 'ERROR' })}>
                              {fmtPct(r.error_rate)}
                            </button>
                          ) : (
                            '0%'
                          )}
                        </td>
                        <td className="num">{fmtNum(r.client_errors)}</td>
                        <td className="num">{fmtMs(r.latency_ms.p50)}</td>
                        <td className="num">{fmtMs(r.latency_ms.p95)}</td>
                        <td className="num">{fmtMs(r.latency_ms.p99)}</td>
                        <td className="num">{fmtAgo(r.last_seen)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  )
}

export default RequestsTab

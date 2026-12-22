import React, { useEffect, useMemo, useState } from 'react'
import { LogEntry, SpanData, TraceDetail, TracesResponse, adminGet } from './adminApi'
import type { TabProps } from './AdminPage'
import { fmtDateTime, fmtMs, fmtTime, usePolling } from './hooks'

interface TracesTabProps extends TabProps {
  selected: string | null
  onSelect: (id: string | null) => void
}

const statusClass = (status: number | null, error: string | null) =>
  error || (status ?? 0) >= 500 ? 'bad' : (status ?? 0) >= 400 ? 'warn' : 'ok'

const Waterfall: React.FC<{ trace: TraceDetail }> = ({ trace }) => {
  const rows = useMemo(() => {
    const depth: Record<string, number> = {}
    const children: Record<string, SpanData[]> = {}
    trace.spans.forEach((s) => {
      const key = s.parent_id || ''
      if (!children[key]) children[key] = []
      children[key].push(s)
    })
    const ordered: SpanData[] = []
    const walk = (parent: string, d: number) => {
      const kids = children[parent] || []
      kids
        .sort((a, b) => a.start_ms - b.start_ms)
        .forEach((s) => {
          depth[s.span_id] = d
          ordered.push(s)
          walk(s.span_id, d + 1)
        })
    }
    walk('', 0)
    return ordered.map((s) => ({ span: s, depth: depth[s.span_id] }))
  }, [trace])
  const total = Math.max(trace.duration_ms, 0.001)

  return (
    <div className="waterfall" role="table" aria-label="Span waterfall">
      <div className="wf-axis" aria-hidden>
        <span>0</span>
        <span>{fmtMs(total / 2)}</span>
        <span>{fmtMs(total)}</span>
      </div>
      {rows.map(({ span, depth }) => {
        const left = (span.start_ms / total) * 100
        const width = Math.max(0.6, (span.duration_ms / total) * 100)
        const attrs = Object.entries(span.attrs)
        return (
          <div
            className={`wf-row ${span.error ? 'wf-error' : ''}`}
            role="row"
            key={span.span_id}
            title={`${span.name}\n${fmtMs(span.duration_ms)} at +${fmtMs(span.start_ms)}${attrs.length ? `\n${attrs.map(([k, v]) => `${k}: ${v}`).join('\n')}` : ''}${span.error ? `\n${span.error}` : ''}`}
          >
            <div className="wf-name" role="cell" style={{ paddingLeft: depth * 12 }}>
              {span.name}
              {span.attrs['db.collection'] && <small> {String(span.attrs['db.collection'])}</small>}
            </div>
            <div className="wf-track" role="cell">
              <span
                className={`wf-bar ${span.name.startsWith('mongo.') ? 'wf-db' : ''}`}
                style={{ left: `${Math.min(left, 99.4)}%`, width: `${Math.min(width, 100 - Math.min(left, 99.4))}%` }}
              />
            </div>
            <div className="wf-dur" role="cell">
              {fmtMs(span.duration_ms)}
            </div>
            {span.error && <div className="wf-errmsg">{span.error}</div>}
          </div>
        )
      })}
      {trace.dropped_spans > 0 && <p className="admin-note">{trace.dropped_spans} more spans were dropped (cap per trace).</p>}
    </div>
  )
}

const TraceView: React.FC<TracesTabProps & { id: string }> = ({ token, onAuthError, id, onSelect, openLogs }) => {
  const { data, error, loading } = usePolling(
    () => adminGet<{ trace: TraceDetail; logs: LogEntry[] }>(`/traces/${encodeURIComponent(id)}`, token),
    [token, id],
    null,
    onAuthError
  )
  return (
    <section className="admin-card">
      <div className="admin-card-head">
        <button type="button" className="admin-btn-quiet" onClick={() => onSelect(null)}>
          ← All traces
        </button>
      </div>
      {loading && <p className="admin-empty">Loading…</p>}
      {error && <p className="admin-error">{error}</p>}
      {data && (
        <>
          <h2 className="trace-title">
            <span className={`pill pill-${statusClass(data.trace.status, data.trace.error)}`}>
              {data.trace.status ?? data.trace.kind}
            </span>{' '}
            {data.trace.name}
          </h2>
          <p className="admin-note">
            {fmtDateTime(data.trace.start)} · {fmtMs(data.trace.duration_ms)} · {data.trace.span_count} spans
            {data.trace.request_id && (
              <>
                {' '}
                · request{' '}
                <button type="button" className="admin-link" onClick={() => openLogs({ requestId: data.trace.request_id || '' })}>
                  {data.trace.request_id}
                </button>
              </>
            )}
          </p>
          {data.trace.error && <p className="admin-error">{data.trace.error}</p>}
          <Waterfall trace={data.trace} />
          <h3>Logs in this trace</h3>
          {data.logs.length === 0 ? (
            <p className="admin-empty">No log lines (they may have aged out of memory).</p>
          ) : (
            <ul className="admin-logs-mini">
              {data.logs.map((l) => (
                <li key={l.seq} className={`log-${l.level.toLowerCase()}`}>
                  <span className="log-time">{fmtTime(l.ts)}</span> <span className="log-level">{l.level}</span> {l.msg}
                  {l.exc && <pre className="log-exc">{l.exc}</pre>}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  )
}

const TracesTab: React.FC<TracesTabProps> = (props) => {
  const { token, onAuthError, selected, onSelect } = props
  const [route, setRoute] = useState('')
  // Debounced, so typing a route sends one request, not one per letter.
  const [routeQuery, setRouteQuery] = useState('')
  useEffect(() => {
    const id = window.setTimeout(() => setRouteQuery(route.trim()), 300)
    return () => window.clearTimeout(id)
  }, [route])
  const [errorsOnly, setErrorsOnly] = useState(false)
  const [slowOnly, setSlowOnly] = useState(false)
  const [savedView, setSavedView] = useState(false)
  const list = usePolling(
    () =>
      adminGet<TracesResponse>('/traces', token, {
        limit: 100,
        route: routeQuery,
        errors: errorsOnly || undefined,
        min_ms: slowOnly ? 300 : undefined,
        saved: savedView || undefined,
      }),
    [token, routeQuery, errorsOnly, slowOnly, savedView],
    selected ? null : 10000,
    onAuthError
  )

  if (selected) return <TraceView {...props} id={selected} />

  return (
    <div className="admin-stack">
      <div className="admin-toolbar admin-toolbar-wrap">
        <div className="admin-seg" role="group" aria-label="Trace source">
          <button type="button" className={savedView ? '' : 'active'} aria-pressed={!savedView} onClick={() => setSavedView(false)}>
            Recent
          </button>
          <button type="button" className={savedView ? 'active' : ''} aria-pressed={savedView} onClick={() => setSavedView(true)}>
            Saved
          </button>
        </div>
        <input type="search" placeholder="Filter by route" value={route} onChange={(e) => setRoute(e.target.value)} aria-label="Route filter" />
        <label className="admin-check">
          <input type="checkbox" checked={errorsOnly} onChange={(e) => setErrorsOnly(e.target.checked)} /> Errors
        </label>
        <label className="admin-check">
          <input type="checkbox" checked={slowOnly} onChange={(e) => setSlowOnly(e.target.checked)} /> Slow (≥300 ms)
        </label>
      </div>
      {list.error && <p className="admin-error">{list.error}</p>}
      {list.data && Object.keys(list.data.jobs).length > 0 && (
        <section className="admin-card">
          <h3>Background jobs (latest run)</h3>
          <ul className="admin-kv">
            {Object.entries(list.data.jobs).map(([name, job]) =>
              job ? (
                <li key={name}>
                  <button type="button" className="admin-link" onClick={() => onSelect(job.trace_id)}>
                    {name}
                  </button>
                  <span>
                    {job.ok ? 'ok' : 'failed'} · {fmtMs(job.duration_ms)} · {fmtDateTime(job.at)}
                  </span>
                </li>
              ) : null
            )}
          </ul>
        </section>
      )}
      <section className="admin-card">
        <h3>
          {savedView ? 'Saved traces' : 'Recent traces'}{' '}
          {list.data && !list.data.saved && (
            <small>
              ({list.data.size} / {list.data.capacity} in memory)
            </small>
          )}
        </h3>
        {savedView && list.data?.persist && (
          <p className="admin-note">
            {list.data.persist.enabled
              ? `Errors, requests over ${list.data.persist.slow_ms} ms and background jobs, kept for ${list.data.persist.ttl_days} days so they survive restarts.`
              : 'Saving traces is turned off (TRACE_PERSIST_ENABLED=false).'}
            {list.data.persist.last_error && <> Last save error: {list.data.persist.last_error}</>}
          </p>
        )}
        {list.loading && !list.data && <p className="admin-empty">Loading…</p>}
        {list.data && list.data.items.length === 0 && <p className="admin-empty">No traces match.</p>}
        {list.data && list.data.items.length > 0 && (
          <div className="admin-table-wrap">
            <table className="admin-table admin-table-click">
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Status</th>
                  <th>Name</th>
                  <th className="num">Duration</th>
                  <th className="num">Spans</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((t) => (
                  <tr key={t.trace_id} onClick={() => onSelect(t.trace_id)} tabIndex={0} onKeyDown={(e) => e.key === 'Enter' && onSelect(t.trace_id)}>
                    <td>{savedView ? fmtDateTime(t.start) : fmtTime(t.start)}</td>
                    <td>
                      <span className={`pill pill-${statusClass(t.status, t.error)}`}>{t.status ?? t.kind}</span>
                    </td>
                    <td>
                      <code>{t.name}</code>
                      {t.reason && <small> {t.reason}</small>}
                    </td>
                    <td className="num">{fmtMs(t.duration_ms)}</td>
                    <td className="num">{t.span_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  )
}

export default TracesTab

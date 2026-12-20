import React, { useEffect, useRef, useState } from 'react'
import { AdminApiError, LogEntry, LogsResponse, adminGet } from './adminApi'
import type { TabProps } from './AdminPage'
import { fmtTime } from './hooks'

const LEVELS = ['', 'INFO', 'WARNING', 'ERROR']
const MAX_ROWS = 500
const POLL_MS = 3000

interface LogsTabProps extends TabProps {
  initialFilter: { requestId?: string; level?: string }
}

const LogsTab: React.FC<LogsTabProps> = ({ token, onAuthError, openTrace, initialFilter }) => {
  const [level, setLevel] = useState(initialFilter.level || '')
  const [q, setQ] = useState('')
  const [query, setQuery] = useState('') // debounced
  const [requestId, setRequestId] = useState(initialFilter.requestId || '')
  const [live, setLive] = useState(true)
  const [rows, setRows] = useState<LogEntry[]>([])
  const [error, setError] = useState<string | null>(null)
  const [expanded, setExpanded] = useState<number | null>(null)
  const lastSeq = useRef<number | null>(null)
  const authRef = useRef(onAuthError)
  authRef.current = onAuthError

  useEffect(() => {
    const id = window.setTimeout(() => setQuery(q), 300)
    return () => window.clearTimeout(id)
  }, [q])

  // Reload from scratch when filters change, then tail with ?after=<seq>.
  useEffect(() => {
    let cancelled = false
    // A slow API (cold start) can take longer than POLL_MS. Skip ticks while a
    // request is out, or two tails with the same ?after= would add the same rows.
    let inFlight = false
    lastSeq.current = null
    setRows([])

    const fetchLogs = async () => {
      if (inFlight) return
      inFlight = true
      try {
        const res = await adminGet<LogsResponse>('/logs', token, {
          level,
          q: query,
          request_id: requestId,
          after: lastSeq.current ?? undefined,
          limit: lastSeq.current === null ? 200 : 500,
        })
        if (cancelled) return
        setError(null)
        if (lastSeq.current === null) {
          setRows(res.items) // newest first
        } else if (res.items.length) {
          // tail returns oldest first
          setRows((prev) => [...[...res.items].reverse(), ...prev].slice(0, MAX_ROWS))
        }
        lastSeq.current = res.last_seq
      } catch (err) {
        if (cancelled) return
        if (err instanceof AdminApiError && (err.status === 401 || err.status === 404)) authRef.current(err)
        else setError(err instanceof Error ? err.message : String(err))
      } finally {
        inFlight = false
      }
    }

    fetchLogs()
    if (!live) return () => {
      cancelled = true
    }
    const id = window.setInterval(() => {
      if (document.visibilityState === 'visible') fetchLogs()
    }, POLL_MS)
    return () => {
      cancelled = true
      window.clearInterval(id)
    }
  }, [token, level, query, requestId, live])

  return (
    <div className="admin-stack">
      <div className="admin-toolbar admin-toolbar-wrap">
        <select value={level} onChange={(e) => setLevel(e.target.value)} aria-label="Minimum level">
          {LEVELS.map((l) => (
            <option key={l} value={l}>
              {l ? `${l}+` : 'All levels'}
            </option>
          ))}
        </select>
        <input type="search" placeholder="Search messages" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search" />
        <input
          type="search"
          placeholder="Request id"
          value={requestId}
          onChange={(e) => setRequestId(e.target.value.trim())}
          aria-label="Request id"
        />
        <label className="admin-check">
          <input type="checkbox" checked={live} onChange={(e) => setLive(e.target.checked)} /> Live
        </label>
      </div>
      {error && <p className="admin-error">{error}</p>}
      <section className="admin-card admin-logs">
        {rows.length === 0 ? (
          <p className="admin-empty">No matching log lines in memory.</p>
        ) : (
          <ul>
            {rows.map((r) => (
              <li key={`${r.seq}-${r.ts}`} className={`log-${r.level.toLowerCase()}`}>
                <button type="button" className="log-line" onClick={() => setExpanded(expanded === r.seq ? null : r.seq)}>
                  <span className="log-time">{fmtTime(r.ts)}</span>
                  <span className="log-level">{r.level}</span>
                  <span className="log-msg">{r.msg}</span>
                </button>
                {expanded === r.seq && (
                  <div className="log-detail">
                    <div>
                      <span>logger</span> <code>{r.logger}</code>
                    </div>
                    {r.request_id && (
                      <div>
                        <span>request</span>{' '}
                        <button type="button" className="admin-link" onClick={() => setRequestId(r.request_id || '')}>
                          {r.request_id}
                        </button>
                      </div>
                    )}
                    {r.trace_id && (
                      <div>
                        <span>trace</span>{' '}
                        <button type="button" className="admin-link" onClick={() => openTrace(r.trace_id as string)}>
                          open trace →
                        </button>
                      </div>
                    )}
                    {Object.keys(r.extra).length > 0 && <pre>{JSON.stringify(r.extra, null, 2)}</pre>}
                    {r.exc && <pre className="log-exc">{r.exc}</pre>}
                  </div>
                )}
                {expanded !== r.seq && r.exc && <span className="log-has-exc">traceback ▸</span>}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}

export default LogsTab

import React, { useCallback, useState } from 'react'
import { AdminApiError, adminGet, tokenStore } from './adminApi'
import OverviewTab from './OverviewTab'
import GamesTab from './GamesTab'
import RequestsTab from './RequestsTab'
import LogsTab from './LogsTab'
import TracesTab from './TracesTab'
import './admin.css'

type Tab = 'overview' | 'games' | 'requests' | 'logs' | 'traces'

const TABS: { id: Tab; label: string }[] = [
  { id: 'overview', label: 'Overview' },
  { id: 'games', label: 'Players & games' },
  { id: 'requests', label: 'Requests' },
  { id: 'logs', label: 'Logs' },
  { id: 'traces', label: 'Traces' },
]

export interface TabProps {
  token: string
  onAuthError: (err: AdminApiError) => void
  openTrace: (traceId: string) => void
  openLogs: (filter: { requestId?: string; level?: string }) => void
}

const TokenGate: React.FC<{ onToken: (t: string) => void; message: string | null }> = ({ onToken, message }) => {
  const [value, setValue] = useState('')
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState<string | null>(message)

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    const token = value.trim()
    if (!token) return
    setChecking(true)
    setError(null)
    try {
      await adminGet('/logs', token, { limit: 1 })
      onToken(token)
    } catch (err) {
      if (err instanceof AdminApiError && err.status === 404) {
        setError('The admin API is disabled. Set ADMIN_TOKEN on the backend and restart it.')
      } else if (err instanceof AdminApiError && err.status === 401) {
        setError('That token was rejected.')
      } else {
        setError(err instanceof Error ? err.message : String(err))
      }
    } finally {
      setChecking(false)
    }
  }

  return (
    <div className="admin-gate">
      <form className="admin-card admin-gate-card" onSubmit={submit}>
        <h1>WhereDid admin</h1>
        <p>Enter the admin token. It's kept only for this browser tab.</p>
        <input
          type="password"
          autoComplete="current-password"
          placeholder="ADMIN_TOKEN"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          autoFocus
          aria-label="Admin token"
        />
        <button type="submit" disabled={checking}>
          {checking ? 'Checking…' : 'Unlock'}
        </button>
        {error && <p className="admin-error">{error}</p>}
      </form>
    </div>
  )
}

const AdminPage: React.FC = () => {
  const [token, setToken] = useState(tokenStore.get())
  const [gateMessage, setGateMessage] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>('overview')
  const [traceId, setTraceId] = useState<string | null>(null)
  const [logFilter, setLogFilter] = useState<{ requestId?: string; level?: string }>({})

  const onAuthError = useCallback((err: AdminApiError) => {
    tokenStore.clear()
    setToken('')
    setGateMessage(
      err.status === 404
        ? 'The admin API is disabled. Set ADMIN_TOKEN on the backend and restart it.'
        : 'Your session token was rejected. Enter it again.'
    )
  }, [])

  if (!token) {
    return (
      <TokenGate
        message={gateMessage}
        onToken={(t) => {
          tokenStore.set(t)
          setToken(t)
          setGateMessage(null)
        }}
      />
    )
  }

  const props: TabProps = {
    token,
    onAuthError,
    openTrace: (id) => {
      setTraceId(id)
      setTab('traces')
    },
    openLogs: (filter) => {
      setLogFilter(filter)
      setTab('logs')
    },
  }

  return (
    <div className="admin">
      <header className="admin-header">
        <h1>WhereDid admin</h1>
        <div className="admin-header-actions">
          <a href="#" onClick={() => (window.location.hash = '')}>
            Back to game
          </a>
          <button
            type="button"
            className="admin-btn-quiet"
            onClick={() => {
              tokenStore.clear()
              setToken('')
            }}
          >
            Lock
          </button>
        </div>
      </header>
      <nav className="admin-tabs" role="tablist">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            aria-selected={tab === t.id}
            className={tab === t.id ? 'active' : ''}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </nav>
      <main className="admin-main">
        {tab === 'overview' && <OverviewTab {...props} />}
        {tab === 'games' && <GamesTab {...props} />}
        {tab === 'requests' && <RequestsTab {...props} />}
        {tab === 'logs' && <LogsTab {...props} initialFilter={logFilter} />}
        {tab === 'traces' && <TracesTab {...props} selected={traceId} onSelect={setTraceId} />}
      </main>
    </div>
  )
}

export default AdminPage

import { useCallback, useEffect, useRef, useState } from 'react'
import { AdminApiError } from './adminApi'

/**
 * Fetch on mount / when deps change, and optionally poll while the tab is
 * visible. `onAuthError` is called on 401 so the page can ask for the token.
 */
export function usePolling<T>(
  fetcher: () => Promise<T>,
  deps: unknown[],
  intervalMs: number | null,
  onAuthError: (err: AdminApiError) => void
) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const fetcherRef = useRef(fetcher)
  fetcherRef.current = fetcher
  const authRef = useRef(onAuthError)
  authRef.current = onAuthError

  // Only the most recent request may write, so a slow response for old
  // filters (a range toggle, a route typed a letter at a time) can't land
  // after a newer one and replace it.
  const seq = useRef(0)

  const load = useCallback(async () => {
    const mine = ++seq.current
    try {
      const result = await fetcherRef.current()
      if (mine !== seq.current) return
      setData(result)
      setError(null)
    } catch (err) {
      if (mine !== seq.current) return
      if (err instanceof AdminApiError && (err.status === 401 || err.status === 404)) {
        authRef.current(err)
        return
      }
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      if (mine === seq.current) setLoading(false)
    }
  }, [])

  useEffect(() => {
    setLoading(true)
    load()
    if (!intervalMs) return
    const id = window.setInterval(() => {
      if (document.visibilityState === 'visible') load()
    }, intervalMs)
    return () => window.clearInterval(id)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, intervalMs, load])

  return { data, error, loading, reload: load }
}

export const fmtMs = (v: number | null | undefined) =>
  v === null || v === undefined ? '—' : v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${v.toFixed(v < 10 ? 1 : 0)} ms`

export const fmtPct = (v: number | null | undefined, digits = 1) =>
  v === null || v === undefined ? '—' : `${(v * 100).toFixed(digits)}%`

export const fmtNum = (v: number | null | undefined) =>
  v === null || v === undefined ? '—' : v.toLocaleString()

export const fmtTime = (epochSeconds: number) =>
  new Date(epochSeconds * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })

export const fmtDateTime = (epochSeconds: number) =>
  new Date(epochSeconds * 1000).toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })

export const fmtAgo = (epochSeconds: number) => {
  const s = Math.max(0, Date.now() / 1000 - epochSeconds)
  if (s < 60) return `${Math.round(s)}s ago`
  if (s < 3600) return `${Math.round(s / 60)}m ago`
  if (s < 86400) return `${Math.round(s / 3600)}h ago`
  return `${Math.round(s / 86400)}d ago`
}

export const fmtDuration = (seconds: number) => {
  const d = Math.floor(seconds / 86400)
  const h = Math.floor((seconds % 86400) / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  if (d) return `${d}d ${h}h`
  if (h) return `${h}h ${m}m`
  return `${m}m ${Math.floor(seconds % 60)}s`
}

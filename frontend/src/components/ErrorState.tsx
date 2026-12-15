import React, { useEffect, useRef, useState } from 'react'
import { ApiErrorInfo } from '../services/errors'

interface ErrorStateProps {
  error: ApiErrorInfo
  onRetry: () => void
}

// Seconds before an automatic retry, for errors that usually clear up on
// their own (backend still syncing ESPN data, server restarting).
const AUTO_RETRY: Partial<Record<ApiErrorInfo['kind'], number>> = {
  syncing: 5,
  offline: 10,
  server: 10,
}

/**
 * What players see when an API call fails: a plain-language reason, a retry
 * button, and for transient failures an automatic retry countdown.
 */
const ErrorState: React.FC<ErrorStateProps> = ({ error, onRetry }) => {
  const delay = error.retryable ? AUTO_RETRY[error.kind] : undefined
  const [secondsLeft, setSecondsLeft] = useState(delay ?? 0)
  const retryRef = useRef(onRetry)
  retryRef.current = onRetry

  // Restart the countdown whenever a new error arrives.
  useEffect(() => {
    if (!delay) return
    setSecondsLeft(delay)
    const id = window.setInterval(() => setSecondsLeft((s) => Math.max(s - 1, 0)), 1000)
    return () => window.clearInterval(id)
  }, [delay, error])

  useEffect(() => {
    if (delay && secondsLeft === 0) retryRef.current()
  }, [delay, secondsLeft])

  return (
    <div className={`error-state ${error.kind}`} role="alert">
      <h2>{error.title}</h2>
      <p>{error.message}</p>
      <button type="button" onClick={onRetry}>
        Try again
      </button>
      {delay ? (
        <p className="error-auto">Retrying automatically in {secondsLeft}s…</p>
      ) : null}
    </div>
  )
}

export default ErrorState

import axios from 'axios'

export type ApiErrorKind = 'offline' | 'syncing' | 'notFound' | 'server' | 'unknown'

export interface ApiErrorInfo {
  kind: ApiErrorKind
  title: string
  message: string
  // Transient states (backend still syncing, server unreachable) are worth an
  // automatic retry; a 404 or 400 will not fix itself.
  retryable: boolean
}

/**
 * Turn any thrown value from an API call into something we can show a
 * player. Keeps raw axios/driver text out of the UI.
 */
export function describeError(err: unknown, fallback = 'Something went wrong.'): ApiErrorInfo {
  if (axios.isAxiosError(err)) {
    const status = err.response?.status
    const detail = (err.response?.data as { detail?: unknown } | undefined)?.detail
    const detailText = typeof detail === 'string' ? detail : null

    if (!err.response) {
      return {
        kind: 'offline',
        title: "Can't reach the server",
        message:
          typeof navigator !== 'undefined' && navigator.onLine === false
            ? "You're offline. Check your connection and try again."
            : 'The WhereDid server is not responding. It may be restarting, so try again in a moment.',
        retryable: true,
      }
    }
    if (status === 503) {
      return {
        kind: 'syncing',
        title: 'Warming up',
        message:
          detailText ||
          'Player data is still syncing from ESPN. This usually takes under a minute.',
        retryable: true,
      }
    }
    if (status === 404) {
      return { kind: 'notFound', title: 'Not found', message: detailText || fallback, retryable: false }
    }
    if (status && status >= 500) {
      return {
        kind: 'server',
        title: 'Server error',
        message: 'The server hit a problem. Try again in a moment.',
        retryable: true,
      }
    }
    return { kind: 'unknown', title: 'Something went wrong', message: detailText || fallback, retryable: false }
  }
  return { kind: 'unknown', title: 'Something went wrong', message: fallback, retryable: false }
}

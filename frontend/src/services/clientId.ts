/**
 * Anonymous, random per-browser id used only for counting daily active
 * players. It's never tied to anything personal, and the backend stores only
 * a salted hash of it that changes every day.
 */
const KEY = 'wheredid:cid'

let cached: string | null = null

const randomId = (): string => {
  try {
    if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) return crypto.randomUUID()
  } catch {
    // fall through
  }
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`
}

export function getClientId(): string {
  if (cached) return cached
  try {
    cached = window.localStorage.getItem(KEY)
    if (!cached) {
      cached = randomId()
      window.localStorage.setItem(KEY, cached)
    }
  } catch {
    cached = cached || randomId() // storage blocked: per-page-load id
  }
  return cached
}

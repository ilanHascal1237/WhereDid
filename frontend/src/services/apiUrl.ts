// Where the frontend sends API calls. Shared by the app (gameService.ts) and
// the build (vite.config.ts), so a production build can't ship without it.

/** Local backend, used only by `npm run dev` and tests when VITE_API_URL is unset. */
export const DEV_API_URL = 'http://127.0.0.1:8000'

/**
 * Resolve VITE_API_URL to a base URL with no trailing slash.
 *
 * In production it is required: a missing or malformed value used to fall
 * back to 127.0.0.1 silently, which makes every player's browser call
 * their own machine and the game shows "can't reach the server".
 */
export function resolveApiUrl(raw: string | undefined, production: boolean): string {
  const value = (raw ?? '').trim()
  if (!value) {
    if (production) {
      throw new Error(
        'VITE_API_URL is not set. Production builds need the API base URL, e.g. ' +
          'VITE_API_URL=https://wheredid-api.onrender.com (Cloudflare Pages: Settings > ' +
          'Variables and Secrets, for both Production and Preview). For a local build, ' +
          'put it in frontend/.env.local; see frontend/.env.example.'
      )
    }
    return DEV_API_URL
  }
  let url: URL
  try {
    url = new URL(value)
  } catch {
    throw new Error(`VITE_API_URL is not a valid URL: "${value}"`)
  }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') {
    throw new Error(`VITE_API_URL must start with https:// or http://, got "${value}"`)
  }
  return value.replace(/\/+$/, '')
}

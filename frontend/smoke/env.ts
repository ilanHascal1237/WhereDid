/**
 * Targets for the post-deploy smoke test. Production by default; override
 * with env vars to point it at another deploy (docs/ci.md).
 */
const trimSlash = (url: string) => url.replace(/\/+$/, '')

export const SITE_URL = trimSlash(process.env.SMOKE_SITE_URL || 'https://wheredid.pages.dev')
export const API_URL = trimSlash(process.env.SMOKE_API_URL || 'https://wheredid-api.onrender.com')
/** When set, the site's version.json must report this commit. */
export const EXPECTED_COMMIT = (process.env.SMOKE_EXPECT_COMMIT || '').trim().toLowerCase()
/** Fail, rather than skip, when the site has no version.json (set in CI). */
export const REQUIRE_VERSION = process.env.SMOKE_REQUIRE_VERSION === 'true'
export const GAME_TZ = 'America/New_York'

/** Today's game date (YYYY-MM-DD) in GAME_TZ, as the server computes it. */
export function gameToday(now = new Date()): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone: GAME_TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(now)
}

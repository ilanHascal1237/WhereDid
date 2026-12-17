import { test, expect, WEB_URL } from './fixtures'

// The build writes version.json (vite.config.ts, versionFile). On Cloudflare
// Pages it holds the deployed commit, which the post-deploy smoke test waits
// for (docs/ci.md). The e2e build isn't a Pages build, so the commit is null.
test('the build publishes version.json', async ({ request }) => {
  const res = await request.get(`${WEB_URL}/version.json`)
  expect(res.status()).toBe(200)
  expect(res.headers()['content-type']).toContain('application/json')
  expect(await res.json()).toEqual({ commit: null })
})

/// <reference types="vitest/config" />
import { readFileSync } from 'node:fs'
import { defineConfig, loadEnv, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'

/**
 * Writes dist/version.json, {"commit": "<sha>"}, so anyone can see which
 * commit the live site was built from. The post-deploy smoke test
 * (.github/workflows/smoke.yml) polls it to wait for a new release.
 * Cloudflare Pages sets CF_PAGES_COMMIT_SHA during its build; elsewhere
 * (local, CI, e2e) the commit is null. A commit hash isn't secret: the repo
 * is public.
 */
function versionFile(): Plugin {
  const sha = (process.env.CF_PAGES_COMMIT_SHA ?? '').trim().toLowerCase()
  const commit = /^[0-9a-f]{40}$/.test(sha) ? sha : null
  return {
    name: 'wheredid-version-file',
    apply: 'build',
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'version.json', source: JSON.stringify({ commit }) + '\n' })
    },
  }
}

// https://vitejs.dev/config/
export default defineConfig(({ command, mode }) => {
  // A production build must know where the API is: without VITE_API_URL the
  // app would call 127.0.0.1 from every player's browser. Fail the build
  // instead. Env vars from the environment (CI, Cloudflare Pages) and from
  // .env files are both checked.
  // (Same rule as src/services/apiUrl.ts, which the app uses at runtime and
  // which is unit-tested; kept inline so this config has no app imports.)
  if (command === 'build' && mode === 'production') {
    const apiUrl = (loadEnv(mode, '.', 'VITE_').VITE_API_URL ?? '').trim()
    if (!apiUrl) {
      throw new Error(
        'VITE_API_URL is not set. Production builds need the API base URL, e.g. ' +
          'VITE_API_URL=https://wheredid-api.onrender.com (Cloudflare Pages: Settings > ' +
          'Variables and Secrets, for both Production and Preview). For a local build, ' +
          'put it in frontend/.env.local; see frontend/.env.example.'
      )
    }
    if (!/^https?:\/\/[^\s/]+/.test(apiUrl)) {
      throw new Error(`VITE_API_URL must be an http(s) URL, got "${apiUrl}"`)
    }
    // On Cloudflare Pages (CF_PAGES=1), public/_headers is served, and its CSP
    // connect-src lists the one API origin the page may call. If VITE_API_URL
    // points anywhere else, every API request would be blocked in the browser,
    // so fail the build instead. CI and e2e builds use other API URLs and
    // don't serve _headers, so they skip this.
    if (process.env.CF_PAGES === '1') {
      const headers = readFileSync(new URL('./public/_headers', import.meta.url), 'utf8')
      // Only the header line itself; the comments above it mention connect-src too.
      const connectSrc =
        /^\s*Content-Security-Policy:.*?connect-src([^;]*)/m.exec(headers)?.[1].trim().split(/\s+/) ?? []
      const origin = new URL(apiUrl).origin
      if (!connectSrc.includes(origin)) {
        throw new Error(
          `VITE_API_URL's origin ${origin} is not in the CSP connect-src in ` +
            `public/_headers (${connectSrc.join(' ')}). Add it there, or the site can't reach the API.`
        )
      }
    }
  }

  return {
    plugins: [react(), versionFile()],
    test: {
      // Unit tests only; the Playwright suite in e2e/ runs with `npm run test:e2e`.
      include: ['src/**/*.test.{ts,tsx}'],
      // Load real CSS (vitest stubs it as empty by default), so
      // admin-tokens.test.ts can read stylesheets with ?raw.
      css: true,
    },
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: 'http://localhost:8000',
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ''),
        },
      },
    },
  }
})

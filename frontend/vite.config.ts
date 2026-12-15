/// <reference types="vitest/config" />
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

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
  }

  return {
    plugins: [react()],
    test: {
      // Unit tests only; the Playwright suite in e2e/ runs with `npm run test:e2e`.
      include: ['src/**/*.test.{ts,tsx}'],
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

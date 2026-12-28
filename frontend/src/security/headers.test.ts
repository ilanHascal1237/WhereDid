// Keeps public/_headers (Cloudflare Pages) in step with index.html, so the
// Content-Security-Policy can't silently break the app. See docs/security.md.
import { describe, expect, it } from 'vitest'
import indexHtml from '../../index.html?raw'
import headersFile from '../../public/_headers?raw'

const csp = (() => {
  const line = headersFile.split('\n').find((l) => l.trim().startsWith('Content-Security-Policy:'))
  return line ? line.split('Content-Security-Policy:')[1].trim() : ''
})()

const directive = (name: string): string[] => {
  const found = csp.split(';').map((d) => d.trim()).find((d) => d.startsWith(`${name} `))
  return found ? found.split(/\s+/).slice(1) : []
}

async function sha256(text: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
  return `'sha256-${btoa(String.fromCharCode(...new Uint8Array(digest)))}'`
}

describe('Cloudflare Pages _headers', () => {
  it('has a CSP that denies by default and cannot be framed', () => {
    expect(directive('default-src')).toEqual(["'none'"])
    expect(directive('frame-ancestors')).toEqual(["'none'"])
    expect(directive('object-src')).toEqual(["'none'"])
    expect(directive('script-src')).not.toContain("'unsafe-inline'")
    expect(directive('script-src')).not.toContain("'unsafe-eval'")
  })

  it('allows every inline script in index.html by hash', async () => {
    const inline = [...indexHtml.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1])
    expect(inline.length).toBeGreaterThan(0)
    for (const body of inline) {
      const hash = await sha256(body)
      // On failure, put this hash in public/_headers (script-src).
      expect(directive('script-src'), `missing ${hash}`).toContain(hash)
    }
  })

  it('allows the external hosts index.html loads from', () => {
    for (const href of indexHtml.matchAll(/href="(https:\/\/[^/"]+)/g)) {
      const origin = href[1]
      if (origin === 'https://fonts.googleapis.com') expect(directive('style-src')).toContain(origin)
    }
    expect(directive('font-src')).toContain('https://fonts.gstatic.com')
  })

  it('allows only the production API, not every Render service', () => {
    expect(directive('connect-src')).toEqual(["'self'", 'https://wheredid-api.onrender.com'])
    expect(directive('connect-src').join(' ')).not.toContain('*')
  })

  it('allows ESPN images', () => {
    expect(directive('img-src')).toContain('https://a.espncdn.com')
  })

  it('allows no data: images, since the favicon is a file now', () => {
    expect(directive('img-src')).toEqual(["'self'", 'https://a.espncdn.com'])
    expect(directive('img-src')).not.toContain('data:')
  })

  it('sets the other security headers', () => {
    for (const name of [
      'Strict-Transport-Security',
      'X-Content-Type-Options: nosniff',
      'Referrer-Policy',
      'Permissions-Policy',
    ]) {
      expect(headersFile).toContain(name)
    }
  })
})

describe('index.html icons and link preview', () => {
  const publicFiles = Object.keys(import.meta.glob('../../public/*', { query: '?url' })).map((p) =>
    p.split('/').pop(),
  )

  it('points at files that exist in public/', () => {
    const icons = [...indexHtml.matchAll(/<link rel="[^"]*icon" href="\/([^"]+)"/g)].map((m) => m[1])
    expect(icons).toHaveLength(3)
    const image = /property="og:image" content="https:\/\/[^/"]+\/([^"]+)"/.exec(indexHtml)?.[1]
    for (const file of [...icons, image]) expect(publicFiles).toContain(file)
  })

  it('links the icons as files, not data: URIs', () => {
    expect(indexHtml).not.toMatch(/<link[^>]*href="data:/)
  })

  it('gives the link preview absolute URLs', () => {
    expect(indexHtml).toMatch(/property="og:url" content="https:\/\/[^"]+"/)
    expect(indexHtml).toMatch(/property="og:image" content="https:\/\/[^"]+"/)
  })
})

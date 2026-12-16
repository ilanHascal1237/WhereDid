import { describe, expect, it } from 'vitest'
import { DEV_API_URL, resolveApiUrl } from './apiUrl'

describe('resolveApiUrl', () => {
  it('fails a production build when VITE_API_URL is unset or blank', () => {
    expect(() => resolveApiUrl(undefined, true)).toThrow(/VITE_API_URL is not set/)
    expect(() => resolveApiUrl('', true)).toThrow(/VITE_API_URL is not set/)
    expect(() => resolveApiUrl('   ', true)).toThrow(/VITE_API_URL is not set/)
  })

  it('falls back to the local API outside production', () => {
    expect(resolveApiUrl(undefined, false)).toBe(DEV_API_URL)
    expect(resolveApiUrl('', false)).toBe(DEV_API_URL)
  })

  it('uses the configured URL without trailing slashes', () => {
    expect(resolveApiUrl('https://wheredid-api.onrender.com/', true)).toBe(
      'https://wheredid-api.onrender.com'
    )
    expect(resolveApiUrl(' http://127.0.0.1:8200 ', true)).toBe('http://127.0.0.1:8200')
  })

  it('rejects values that are not http(s) URLs, in any mode', () => {
    expect(() => resolveApiUrl('wheredid-api.onrender.com', true)).toThrow(/not a valid URL/)
    expect(() => resolveApiUrl('ftp://example.com', false)).toThrow(/https:\/\/ or http:\/\//)
  })
})

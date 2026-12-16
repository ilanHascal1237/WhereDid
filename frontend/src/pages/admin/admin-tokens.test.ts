/**
 * Every CSS custom property the admin view reads must be defined somewhere.
 * An undefined var() fails silently: the browser drops the property, which is
 * how a token rename once left every admin chart line without a stroke.
 */
import { describe, expect, it } from 'vitest'

/** Names declared as `--name:` in a stylesheet. */
const definedVars = (css: string) => new Set([...css.matchAll(/(--[\w-]+)\s*:/g)].map((m) => m[1]))
/** Names read through `var(--name` in CSS or in source strings. */
const usedVars = (src: string) => new Set([...src.matchAll(/var\(\s*(--[\w-]+)/g)].map((m) => m[1]))

// Every stylesheet in src, and the admin view's own styles and components.
const allCss = import.meta.glob<string>('../../**/*.css', { query: '?raw', import: 'default', eager: true })
const adminSources = import.meta.glob<string>(['./*.css', './*.tsx'], { query: '?raw', import: 'default', eager: true })

describe('cssVars helpers', () => {
  it('finds definitions, not uses', () => {
    expect(definedVars(':root { --a: 1; --b-2:x }  .x { color: var(--c) }')).toEqual(new Set(['--a', '--b-2']))
  })

  it('finds uses in CSS and TSX strings, including fallbacks', () => {
    const src = `stroke="var(--gold)" style={{ color: 'var( --ink )' }} a { b: var(--x, var(--y)) }`
    expect(usedVars(src)).toEqual(new Set(['--gold', '--ink', '--x', '--y']))
  })
})

describe('admin CSS variables', () => {
  it('are all defined', () => {
    const defined = new Set(Object.values(allCss).flatMap((css) => [...definedVars(css)]))
    const missing = Object.entries(adminSources).flatMap(([file, src]) =>
      [...usedVars(src)].filter((v) => !defined.has(v)).map((v) => `${file}: ${v}`)
    )
    expect(Object.keys(adminSources).length).toBeGreaterThan(5)
    expect(missing).toEqual([])
  })
})

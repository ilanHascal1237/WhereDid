import { describe, expect, it } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import LogoMark from './LogoMark'

describe('LogoMark', () => {
  it('is a decorative svg hidden from assistive tech', () => {
    const html = renderToStaticMarkup(<LogoMark />)
    expect(html).toContain('<svg')
    expect(html).toContain('class="logo-mark"')
    expect(html).toContain('aria-hidden="true"')
    expect(html).toContain('focusable="false"')
    expect(html).not.toContain('<title')
  })

  it('draws the pin and the cap as separate paths, so each can be coloured', () => {
    const html = renderToStaticMarkup(<LogoMark />)
    expect(html.match(/<path/g)).toHaveLength(2)
    expect(html).toContain('class="logo-mark-pin"')
    expect(html).toContain('class="logo-mark-cap"')
  })
})

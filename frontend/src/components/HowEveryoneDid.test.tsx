import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import HowEveryoneDid from './HowEveryoneDid'
import ResultTicket from './ResultTicket'

const MEDIUM = { finished: 612, solvedIn: [88, 190, 121, 47], missed: 166 }

describe('HowEveryoneDid', () => {
  it('shows the standing and a bar per guess count plus Missed', () => {
    const html = renderToStaticMarkup(<HowEveryoneDid dist={MEDIUM} difficulty="medium" won guesses={2} />)
    expect(html).toContain('Better than 54% of 612 Medium players today')
    expect(html).toContain('How everyone did today')
    expect(html.match(/<li/g)).toHaveLength(5)
    expect(html).toContain('2 guesses: 31% of players, including you')
    // Bars are scaled to the longest (2 guesses, 31%).
    expect(html).toContain('width:100%')
    expect(html).toContain(`width:${(27 / 31) * 100}%`)
    // Only this player's row is marked.
    expect(html.match(/class="you"/g)).toHaveLength(1)
    expect(html).toContain(' You</b>')
  })

  it('marks Missed after a loss', () => {
    const html = renderToStaticMarkup(<HowEveryoneDid dist={MEDIUM} difficulty="medium" won={false} guesses={4} />)
    expect(html).toContain('73% of 612 Medium players solved it today')
    expect(html).toContain('Missed: 27% of players, including you')
  })
})

describe('ResultTicket with a distribution', () => {
  // The share text reads the page's origin; there's no DOM in these tests.
  beforeEach(() => vi.stubGlobal('window', { location: { origin: 'https://wheredid.test' } }))
  afterEach(() => vi.unstubAllGlobals())

  const props = {
    won: true,
    player: null,
    trail: ['wrong', 'correct'] as const,
    maxGuesses: 4,
    difficulty: 'medium' as const,
    date: '2026-12-21',
    stats: { streak: 1, played: 1, winRate: 100 },
  }

  it('shows the block for the guesses used', () => {
    const html = renderToStaticMarkup(<ResultTicket {...props} trail={[...props.trail]} distribution={MEDIUM} />)
    expect(html).toContain('How everyone did today')
    expect(html).toContain('2 guesses: 31% of players, including you')
  })

  it('leaves it out without one (below the floor, or the request failed)', () => {
    const html = renderToStaticMarkup(<ResultTicket {...props} trail={[...props.trail]} />)
    expect(html).not.toContain('How everyone did today')
  })
})

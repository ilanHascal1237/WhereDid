import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import HowEveryoneDid from './HowEveryoneDid'
import ResultTicket from './ResultTicket'

const DIST = { finished: 612, solvedIn: [88, 190, 121, 47], missed: 166 }

describe('HowEveryoneDid', () => {
  it('shows the standing and a bar per guess count plus Missed', () => {
    const html = renderToStaticMarkup(<HowEveryoneDid dist={DIST} won guesses={2} maxGuesses={4} />)
    expect(html).toContain('Better than 54% of 612 players today')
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

  it('says how many results the bars cover', () => {
    const html = (finished: number) =>
      renderToStaticMarkup(
        <HowEveryoneDid dist={{ finished, solvedIn: [finished], missed: 0 }} won guesses={1} maxGuesses={4} />
      )
    expect(html(1204)).toContain('>1,204 results<')
    expect(html(1)).toContain('>1 result<')
  })

  it('has no line above the bars when nobody did better', () => {
    const html = renderToStaticMarkup(<HowEveryoneDid dist={DIST} won guesses={1} maxGuesses={4} />)
    expect(html).not.toContain('everyone-standing')
    expect(html).toContain('1 guess: 14% of players, including you')
  })

  it('marks Missed after a loss', () => {
    const html = renderToStaticMarkup(<HowEveryoneDid dist={DIST} won={false} guesses={4} maxGuesses={4} />)
    expect(html).toContain('73% of 612 players solved it today')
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
    const html = renderToStaticMarkup(<ResultTicket {...props} trail={[...props.trail]} distribution={DIST} />)
    expect(html).toContain('How everyone did today')
    expect(html).toContain('2 guesses: 31% of players, including you')
  })

  it('leaves it out without one (the request failed)', () => {
    const html = renderToStaticMarkup(<ResultTicket {...props} trail={[...props.trail]} />)
    expect(html).not.toContain('How everyone did today')
  })
})

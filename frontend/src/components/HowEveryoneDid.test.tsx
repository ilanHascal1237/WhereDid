import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderToStaticMarkup } from 'react-dom/server'
import HowEveryoneDid from './HowEveryoneDid'
import ResultTicket from './ResultTicket'

const DIST = { finished: 612, solvedIn: [88, 190, 121, 47], missed: 166 }

describe('HowEveryoneDid', () => {
  it('shows the headline and a bar per guess count plus Missed', () => {
    const html = renderToStaticMarkup(<HowEveryoneDid dist={DIST} won guesses={2} maxGuesses={4} />)
    expect(html).toContain('You beat 54% of players')
    expect(html).toContain('612 players have finished today')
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

  it('has no bars for the first player to finish', () => {
    const html = renderToStaticMarkup(
      <HowEveryoneDid dist={{ finished: 1, solvedIn: [0, 1], missed: 0 }} won guesses={2} maxGuesses={4} />
    )
    expect(html).toContain('You&#x27;re the first to finish')
    expect(html).not.toContain('<li')
  })

  it('keeps the bars but no headline when the result does not fit the board', () => {
    const html = renderToStaticMarkup(<HowEveryoneDid dist={DIST} won guesses={5} maxGuesses={4} />)
    expect(html).not.toContain('everyone-title')
    expect(html).not.toContain('You beat')
    expect(html.match(/<li/g)).toHaveLength(5)
    expect(html.match(/class="you"/g)).toBeNull()
  })

  it('marks Missed after a loss', () => {
    const html = renderToStaticMarkup(<HowEveryoneDid dist={DIST} won={false} guesses={4} maxGuesses={4} />)
    expect(html).toContain('166 of 612 players missed it today')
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
    date: '2026-12-21',
    stats: { streak: 1, best: 6, won: 18, played: 21 },
  }

  it('shows the block for the guesses used', () => {
    const html = renderToStaticMarkup(<ResultTicket {...props} trail={[...props.trail]} distribution={DIST} />)
    expect(html).toContain('How everyone did today')
    expect(html).toContain('2 guesses: 31% of players, including you')
  })

  it('leaves it out without one (the request failed)', () => {
    const html = renderToStaticMarkup(<ResultTicket {...props} trail={[...props.trail]} />)
    expect(html).not.toContain('How everyone did today')
    expect(html).toContain('Your record')
  })

  it("shows the player's own record", () => {
    const html = renderToStaticMarkup(<ResultTicket {...props} trail={[...props.trail]} />)
    expect(html).toContain('<dt>Streak</dt><dd>1</dd>')
    expect(html).toContain('<dt>Best streak</dt><dd>6</dd>')
    expect(html).toContain('<dt>Solved</dt><dd>18 of 21</dd>')
  })

  it.each([
    [0, 3, '2 guesses, no hints'],
    [1, 3, '2 guesses, 1 hint'],
    [3, 3, '2 guesses, 3 hints'],
    [0, 0, '2 guesses'],
  ])('sums up the round (%i of %i hints)', (hintsUsed, hintsTotal, note) => {
    const html = renderToStaticMarkup(
      <ResultTicket {...props} trail={[...props.trail]} hintsUsed={hintsUsed} hintsTotal={hintsTotal} />
    )
    expect(html).toContain(`>${note}</p>`)
  })
})

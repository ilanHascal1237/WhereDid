import { afterEach, describe, expect, it, vi } from 'vitest'
import { trackDailyFinish } from './analytics'
import type { GameState } from '../types'

// No DOM: the once-per-date guard can't use localStorage, so it sends anyway.
const state = { date: '2026-12-21', difficulty: 'medium' } as unknown as GameState

function sentBody(): Record<string, unknown> {
  const fetchMock = globalThis.fetch as unknown as ReturnType<typeof vi.fn>
  return JSON.parse(fetchMock.mock.calls[0][1].body)
}

describe('trackDailyFinish', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('adds the stat buckets to daily_finish', () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(null, { status: 204 }))))
    trackDailyFinish(state, true, 2, { streakBucket: 4, longestStreakBucket: 5, winRateBucket: 4, playedBucket: 4 })
    expect(sentBody()).toMatchObject({
      type: 'daily_finish',
      date: '2026-12-21',
      won: true,
      guesses: 2,
      streakBucket: 4,
      longestStreakBucket: 5,
      winRateBucket: 4,
      playedBucket: 4,
    })
  })

  it('sends no bucket fields without them', () => {
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response(null, { status: 204 }))))
    trackDailyFinish(state, false, 4)
    const body = sentBody()
    expect(body.type).toBe('daily_finish')
    expect(Object.keys(body).filter((k) => k.endsWith('Bucket'))).toEqual([])
  })
})

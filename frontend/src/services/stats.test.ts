import { afterEach, describe, expect, it, vi } from 'vitest'
import { buildShareText, currentStreak, latestDailyDate, recordDailyWin, Streak } from './stats'

// No DOM here: storage helpers swallow the missing localStorage, so these
// exercise the pure streak rules only.

describe('recordDailyWin', () => {
  const onFive: Streak = { count: 5, lastWonDate: '2026-12-15', best: 5 }

  it('extends the streak on the next calendar day', () => {
    expect(recordDailyWin(onFive, '2026-12-16')).toEqual({
      count: 6,
      lastWonDate: '2026-12-16',
      best: 6,
    })
  })

  it('restarts after a missed day, keeping best', () => {
    expect(recordDailyWin(onFive, '2026-12-18')).toEqual({
      count: 1,
      lastWonDate: '2026-12-18',
      best: 5,
    })
  })

  it('is idempotent for the same date', () => {
    expect(recordDailyWin(onFive, '2026-12-15')).toBe(onFive)
  })

  it('never goes backwards for an older date (stale tab)', () => {
    expect(recordDailyWin(onFive, '2026-12-14')).toBe(onFive)
    expect(recordDailyWin(onFive, '2026-11-01')).toBe(onFive)
  })
})

describe('currentStreak', () => {
  const streak: Streak = { count: 5, lastWonDate: '2026-12-15', best: 5 }

  it('is live on the win day and the day after', () => {
    expect(currentStreak(streak, '2026-12-15')).toBe(5)
    expect(currentStreak(streak, '2026-12-16')).toBe(5)
  })

  it('is 0 after a missed day', () => {
    expect(currentStreak(streak, '2026-12-17')).toBe(0)
  })

  it('is 0 once the shown day is lost', () => {
    expect(currentStreak(streak, '2026-12-16', true)).toBe(0)
  })

  it('drops the streak line from the share text after a loss', () => {
    const text = buildShareText({
      date: '2026-12-16',
      difficulty: 'easy',
      trail: ['wrong', 'wrong', 'wrong'],
      maxGuesses: 3,
      won: false,
      streak: currentStreak(streak, '2026-12-16', true),
    })
    expect(text).not.toContain('streak')
  })
})

describe('buildShareText hint count', () => {
  const base = {
    date: '2026-12-15',
    difficulty: 'easy' as const,
    trail: ['wrong', 'correct'] as ('wrong' | 'correct')[],
    maxGuesses: 6,
    won: true,
    streak: 0,
  }

  it('adds a 💡 count when hints were used', () => {
    expect(buildShareText({ ...base, hintsUsed: 1 })).toBe(
      'WhereDid · Dec 15 · Easy\n🟥 🟩  2/6 · 💡1'
    )
  })

  it('leaves it out for a no-hint solve', () => {
    expect(buildShareText({ ...base, hintsUsed: 0 })).toBe('WhereDid · Dec 15 · Easy\n🟥 🟩  2/6')
    expect(buildShareText(base)).not.toContain('💡')
  })

  it('ends with the game link when a url is given', () => {
    expect(buildShareText({ ...base, streak: 2, url: 'https://wheredid.pages.dev' })).toBe(
      'WhereDid · Dec 15 · Easy\n🟥 🟩  2/6\n🔥 2 day streak\nhttps://wheredid.pages.dev'
    )
  })

  it('adds the link after a loss too', () => {
    const text = buildShareText({
      ...base,
      trail: ['wrong', 'wrong', 'wrong'],
      maxGuesses: 3,
      won: false,
      url: 'https://wheredid.pages.dev',
    })
    expect(text.split('\n').pop()).toBe('https://wheredid.pages.dev')
  })

  it('keeps the count on a loss', () => {
    const text = buildShareText({
      ...base,
      trail: ['wrong', 'wrong', 'wrong'],
      maxGuesses: 3,
      won: false,
      hintsUsed: 3,
    })
    expect(text.split('\n')[1]).toBe('🟥 🟥 🟥  X/3 · 💡3')
  })
})

describe('latestDailyDate', () => {
  afterEach(() => vi.unstubAllGlobals())

  const stubStorage = (keys: string[]) =>
    vi.stubGlobal('window', {
      localStorage: { length: keys.length, key: (i: number) => keys[i] ?? null },
    })

  it('is the newest saved Daily date, ignoring other keys', () => {
    stubStorage([
      'wheredid:daily:2026-12-14',
      'wheredid:dailyResults',
      'wheredid:daily:2026-12-16',
      'wheredid:streak',
      'wheredid:daily:2026-12-15',
      'wheredid:daily:not-a-date',
    ])
    expect(latestDailyDate()).toBe('2026-12-16')
  })

  it('is null with no Daily saved or storage blocked', () => {
    stubStorage(['wheredid:streak'])
    expect(latestDailyDate()).toBeNull()
    vi.stubGlobal('window', {
      get localStorage(): Storage {
        throw new DOMException('blocked', 'SecurityError')
      },
    })
    expect(latestDailyDate()).toBeNull()
  })
})

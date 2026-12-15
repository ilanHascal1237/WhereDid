import { describe, expect, it } from 'vitest'
import { buildShareText, currentStreak, recordDailyWin, Streak } from './stats'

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

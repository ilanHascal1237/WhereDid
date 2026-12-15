import { describe, expect, it } from 'vitest'
import { secondsToMidnight, secondsUntilReset } from './time'

describe('secondsUntilReset', () => {
  const now = new Date('2026-12-16T04:00:00Z') // 23:00 in New York

  it("counts down to the server's reset instant", () => {
    expect(secondsUntilReset('2026-12-16T00:00:00-05:00', undefined, now)).toBe(3600)
  })

  it('never goes negative once the reset has passed (device clock ahead)', () => {
    expect(secondsUntilReset('2026-12-16T00:00:00-05:00', undefined, new Date('2026-12-16T05:00:30Z'))).toBe(0)
  })

  it('falls back to midnight in the given zone', () => {
    expect(secondsUntilReset(undefined, 'America/New_York', now)).toBe(3600)
    expect(secondsUntilReset(undefined, 'America/Los_Angeles', now)).toBe(4 * 3600)
    expect(secondsUntilReset('not a date', undefined, now)).toBe(secondsToMidnight(now))
  })
})

import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  cachedServerToday,
  deviceGameDay,
  fetchServerToday,
  rememberServerToday,
  resetServerToday,
} from './serverDate'

describe('deviceGameDay', () => {
  it('is the date in New York, whatever the device zone', () => {
    // 23:30 Dec 16 in New York is already Dec 17 in UTC.
    expect(deviceGameDay(new Date('2026-12-17T04:30:00Z'))).toBe('2026-12-16')
    expect(deviceGameDay(new Date('2026-12-17T05:00:00Z'))).toBe('2026-12-17')
  })

  it('is null for a zone Intl rejects', () => {
    expect(deviceGameDay(new Date(), 'Not/AZone')).toBeNull()
  })
})

describe('server today', () => {
  afterEach(() => {
    resetServerToday()
    vi.useRealTimers()
  })

  it('asks once and remembers the answer for the day', async () => {
    const load = vi.fn().mockResolvedValue('2026-12-17')
    const [a, b] = await Promise.all([fetchServerToday(load), fetchServerToday(load)])
    expect([a, b]).toEqual(['2026-12-17', '2026-12-17'])
    expect(await fetchServerToday(load)).toBe('2026-12-17')
    expect(load).toHaveBeenCalledTimes(1)
  })

  it('uses a date the Daily page reported without asking', async () => {
    rememberServerToday('2026-12-17')
    const load = vi.fn()
    expect(await fetchServerToday(load)).toBe('2026-12-17')
    expect(load).not.toHaveBeenCalled()
  })

  it('forgets the date once the device day moves on', () => {
    vi.useFakeTimers({ now: new Date('2026-12-17T15:00:00Z') })
    rememberServerToday('2026-12-17')
    expect(cachedServerToday()).toBe('2026-12-17')
    vi.setSystemTime(new Date('2026-12-18T15:00:00Z'))
    expect(cachedServerToday()).toBeNull()
  })

  it('never moves back within a day', () => {
    rememberServerToday('2026-12-17')
    rememberServerToday('2026-12-16')
    expect(cachedServerToday()).toBe('2026-12-17')
  })

  it('resolves to null on failure and asks again next time', async () => {
    const load = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce('2026-12-17')
    expect(await fetchServerToday(load)).toBeNull()
    expect(await fetchServerToday(load)).toBe('2026-12-17')
    expect(load).toHaveBeenCalledTimes(2)
  })
})

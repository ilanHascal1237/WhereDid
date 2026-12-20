import { beforeEach, describe, expect, it, vi } from 'vitest'

const get = vi.hoisted(() => vi.fn())

vi.mock('axios', () => {
  const instance = { get, post: vi.fn(), defaults: { headers: { post: {} } } }
  return { default: { create: () => instance } }
})

// getAllColleges caches the list for the session, so each test loads a fresh module.
async function freshService() {
  vi.resetModules()
  const mod = await import('./gameService')
  return mod.gameService
}

describe('gameService.getAllColleges', () => {
  beforeEach(() => get.mockReset())

  it('returns the colleges and the alias map from /players/colleges', async () => {
    get.mockResolvedValue({
      data: { colleges: ['Ole Miss'], aliases: { Mississippi: 'Ole Miss' } },
    })
    const service = await freshService()
    await expect(service.getAllColleges()).resolves.toEqual({
      colleges: ['Ole Miss'],
      aliases: { Mississippi: 'Ole Miss' },
    })
    expect(get).toHaveBeenCalledWith('/players/colleges')
  })

  it('uses empty lists when the response has no colleges or aliases', async () => {
    get.mockResolvedValue({ data: {} })
    const service = await freshService()
    await expect(service.getAllColleges()).resolves.toEqual({ colleges: [], aliases: {} })
  })

  it('fetches once per session and reuses the list', async () => {
    get.mockResolvedValue({ data: { colleges: ['Duke'], aliases: {} } })
    const service = await freshService()
    await service.getAllColleges()
    await service.getAllColleges()
    expect(get).toHaveBeenCalledTimes(1)
  })

  it('retries on the next call after a failed fetch', async () => {
    get
      .mockRejectedValueOnce(new Error('network down'))
      .mockResolvedValueOnce({ data: { colleges: ['Duke'], aliases: {} } })
    const service = await freshService()
    await expect(service.getAllColleges()).rejects.toThrow('network down')
    await expect(service.getAllColleges()).resolves.toEqual({ colleges: ['Duke'], aliases: {} })
    expect(get).toHaveBeenCalledTimes(2)
  })
})

describe('gameService.getDailyStats', () => {
  beforeEach(() => get.mockReset())

  it('returns the rate and count the server sent', async () => {
    get.mockResolvedValue({
      data: { date: '2026-12-18', players: 1204, finished: 1010, solved: 626, solvedRate: 62 },
    })
    const service = await freshService()
    await expect(service.getDailyStats()).resolves.toEqual({
      date: '2026-12-18',
      players: 1204,
      solvedRate: 62,
    })
  })

  it('returns null when the server hides the counts below its minimum', async () => {
    get.mockResolvedValue({
      data: { date: '2026-12-18', players: null, finished: null, solved: null, solvedRate: null },
    })
    const service = await freshService()
    await expect(service.getDailyStats()).resolves.toBeNull()
  })
})

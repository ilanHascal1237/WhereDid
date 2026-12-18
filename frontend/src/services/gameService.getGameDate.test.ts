import { beforeEach, describe, expect, it, vi } from 'vitest'

const get = vi.hoisted(() => vi.fn())

vi.mock('axios', () => {
  const instance = { get, post: vi.fn(), defaults: { headers: { post: {} } } }
  return { default: { create: () => instance } }
})

import { gameService } from './gameService'

describe('gameService.getGameDate', () => {
  beforeEach(() => get.mockReset())

  it('returns the gameDate from /ready and accepts a 503 status', async () => {
    get.mockResolvedValue({ data: { gameDate: '2026-12-18' } })
    await expect(gameService.getGameDate()).resolves.toBe('2026-12-18')
    const [url, config] = get.mock.calls[0]
    expect(url).toBe('/ready')
    expect(config.validateStatus(200)).toBe(true)
    expect(config.validateStatus(503)).toBe(true)
    expect(config.validateStatus(500)).toBe(false)
  })

  it.each([
    [{}],
    [{ gameDate: 20261218 }],
    [{ gameDate: '12/18/2026' }],
    [{ gameDate: '2026-12-18T00:00' }],
    [null],
  ])('returns null for an unusable body %j', async (data) => {
    get.mockResolvedValue({ data })
    await expect(gameService.getGameDate()).resolves.toBeNull()
  })
})

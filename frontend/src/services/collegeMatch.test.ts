import { describe, expect, it } from 'vitest'
import { matchColleges } from './collegeMatch'

const list = {
  colleges: ['Alabama', 'Mississippi State', 'Ole Miss', 'Southern Miss'],
  aliases: { Mississippi: 'Ole Miss' },
}

describe('matchColleges', () => {
  it('suggests a college by its alias', () => {
    expect(matchColleges(list, 'mississippi')).toEqual(['Mississippi State', 'Ole Miss'])
  })

  it('puts prefix matches first and lists each college once', () => {
    expect(matchColleges(list, 'miss')).toEqual(['Mississippi State', 'Ole Miss', 'Southern Miss'])
  })

  it('returns nothing for an empty query and respects the limit', () => {
    expect(matchColleges(list, '')).toEqual([])
    expect(matchColleges(list, 'a', 2)).toHaveLength(2)
  })

  it('works without aliases', () => {
    expect(matchColleges({ colleges: ['Duke'], aliases: {} }, 'du')).toEqual(['Duke'])
  })
})

import type { CollegeList } from './gameService'

/**
 * Colleges containing `q` (already normalized), prefix matches first. A
 * college also matches through its aliases, so "Mississippi" suggests
 * "Ole Miss".
 */
export function matchColleges({ colleges, aliases }: CollegeList, q: string, limit = 8): string[] {
  if (!q) return []
  // Best match position per college: 0 = starts with q, 1 = contains q.
  const rank = new Map<string, number>()
  const consider = (name: string, college: string) => {
    const i = name.toLowerCase().indexOf(q)
    if (i < 0) return
    const r = i === 0 ? 0 : 1
    rank.set(college, Math.min(rank.get(college) ?? r, r))
  }
  colleges.forEach((c) => consider(c, c))
  Object.entries(aliases).forEach(([alias, college]) => consider(alias, college))
  // Keep the list's own order within each rank (Map keeps insertion order).
  return [...rank.keys()].sort((a, b) => rank.get(a)! - rank.get(b)!).slice(0, limit)
}

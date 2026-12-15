/** Lightest to darkest: cheaper to dearer. */
export const SHADES = ['#f6d9a8', '#efa83f', '#c97f17', '#8f560e', '#4a2905']
const NEAR = 18 // how far from a dot, in map units, still counts as pointing at it

export type District = { name: string; x: number; y: number; median: number; sales: number; shade: number }

/** Which fifth of the districts a median falls in. */
export const shadeOf = (median: number, bands: number[]) => bands.filter((b) => median > b).length

/** The district nearest a point, if one is close enough. */
export function nearest(districts: District[], x: number, y: number, within = NEAR): District | null {
  let best: District | null = null
  let bestGap = within * within
  for (const d of districts) {
    const gap = (d.x - x) ** 2 + (d.y - y) ** 2
    if (gap <= bestGap) {
      best = d
      bestGap = gap
    }
  }
  return best
}

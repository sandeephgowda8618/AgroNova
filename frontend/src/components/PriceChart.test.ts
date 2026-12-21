import { describe, expect, it } from 'vitest'
import { mergeSeries, niceTicks } from './PriceChart'

describe('mergeSeries', () => {
  it('joins the forecast line to the last observed price', () => {
    const pts = mergeSeries(
      [{ period: '2026-01', modal: 100, min: 90, max: 110, n: 3 }, { period: '2026-02', modal: 120, min: 100, max: 130, n: 3 }] as never,
      [{ period: '2026-03', mean: 125, lo80: 115, hi80: 135, lo95: 110, hi95: 140 }] as never,
    )
    expect(pts).toHaveLength(3)
    expect(pts[1]).toMatchObject({ value: 120, mean: 120 })
    expect(pts[2]).toMatchObject({ mean: 125, lo95: 110, hi95: 140 })
    expect(pts[0].mean).toBeUndefined()
  })
  it('leaves history alone without a forecast', () => {
    expect(mergeSeries([{ period: 'p', modal: 1 }] as never, [])).toEqual([{ period: 'p', value: 1 }])
  })
})

describe('niceTicks', () => {
  it('uses round steps inside the range', () => {
    expect(niceTicks(1830, 2470)).toEqual([2000, 2200, 2400])
    expect(niceTicks(0, 1000)).toEqual([0, 250, 500, 750, 1000])
  })
  it('handles a flat range', () => {
    expect(niceTicks(5, 5)).toEqual([5])
  })
})

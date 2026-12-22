import { describe, expect, it } from 'vitest'
import { rainBars } from './FieldConditions'
import type { WeatherDay } from '@/lib/types'

const day = (d: string, rain: number | null, precip: number | null = rain): WeatherDay => ({
  day: d, rain_mm: rain, precipitation_mm: precip, temp_max_c: 30, temp_min_c: 20, precipitation_h: null, et0_mm: null,
  radiation_mj_m2: null, wind_max_kmh: null, soil_moisture_0_7: null, soil_moisture_7_28: null,
})

describe('rainBars', () => {
  it('puts recorded days first, then forecast days after the last recorded one', () => {
    const bars = rainBars([day('2026-12-14', 2), day('2026-12-15', null, 4)], [day('2026-12-15', 9), day('2026-12-16', 1)])
    expect(bars).toEqual([
      { day: '2026-12-14', mm: 2, forecast: false },
      { day: '2026-12-15', mm: 4, forecast: false }, // rain missing → precipitation
      { day: '2026-12-16', mm: 1, forecast: true }, // the overlapping forecast day is dropped
    ])
  })
  it('keeps only the most recent recorded days', () => {
    const obs = Array.from({ length: 60 }, (_, i) => day(`2026-10-${String((i % 28) + 1).padStart(2, '0')}`, i))
    expect(rainBars(obs, [], 45)).toHaveLength(45)
  })
})

import { describe, expect, it } from 'vitest'
import { districtLatest, rainBars } from './FieldConditions'
import type { CropStat, WeatherDay } from '@/lib/types'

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

const stat = (year: string, season: string, area: number | null, prod: number | null, scope: CropStat['scope'] = 'district'): CropStat => ({
  crop: 'Tomato', season, year, scope, state: 'Karnataka', district: 'KOLAR', area_kha: area, production_kt: prod, yield_kg_ha: null,
})

describe('districtLatest', () => {
  it('adds up the seasons of the latest year and recomputes yield from the sums', () => {
    const got = districtLatest([stat('2012', 'Kharif', 9, 90), stat('2013', 'Kharif', 4, 100), stat('2013', 'Rabi', 1, 20),
      stat('2024-25', 'Total', 500, 9000, 'national')])
    expect(got).toEqual({ year: '2013', area_ha: 5000, production_t: 120000, yield_kg_ha: 24000, seasons: 2 })
  })
  it('leaves production and yield empty when no season reports production, and is empty with no district rows', () => {
    expect(districtLatest([stat('2013', 'Whole Year', 2, null)])).toMatchObject({ area_ha: 2000, production_t: null, yield_kg_ha: null })
    expect(districtLatest([stat('2024-25', 'Total', 500, 9000, 'national')])).toBeNull()
    expect(districtLatest([stat('2003', 'Whole Year', 6.6, 66.5)])).toBeNull() // too old to show
  })
})

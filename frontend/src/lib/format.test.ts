import { describe, expect, it } from 'vitest'
import { change, date, loc, number, percent, relative, rupees } from './format'

describe('format', () => {
  it('maps app languages to Indian locales', () => {
    expect(loc('kn')).toBe('kn-IN')
    expect(loc('xx')).toBe('en-IN')
  })
  it('formats rupees with Indian grouping and handles missing values', () => {
    expect(rupees(1234567)).toBe('₹12,34,567')
    expect(rupees(null)).toBe('—')
    expect(rupees(Number.NaN)).toBe('—')
  })
  it('formats numbers and percentages', () => {
    expect(number(1234.56, 'en', 1)).toBe('1,234.6')
    expect(number(undefined)).toBe('—')
    expect(percent(0.123)).toBe('12.3%')
    expect(percent(0.05, 'en', 0, true)).toBe('+5%')
    expect(percent(null)).toBe('—')
  })
  it('formats dates, treating YYYY-MM-DD as a local date', () => {
    expect(date('2026-03-05')).toBe('5 Mar')
    expect(date(null)).toBe('—')
    expect(date('nonsense')).toBe('—')
  })
  it('formats relative times across units', () => {
    const now = Date.parse('2026-06-01T12:00:00Z')
    expect(relative('2026-06-01T11:59:30Z', 'en', now)).toBe('30 seconds ago')
    expect(relative('2026-06-01T11:55:00Z', 'en', now)).toBe('5 minutes ago')
    expect(relative('2026-06-01T09:00:00Z', 'en', now)).toBe('3 hours ago')
    expect(relative('2026-05-31T12:00:00Z', 'en', now)).toBe('yesterday')
    expect(relative('2026-01-01T12:00:00Z', 'en', now)).toBe('1 Jan 2026')
    expect(relative(null)).toBe('')
  })
  it('computes change and guards zero or missing baselines', () => {
    expect(change(110, 100)).toBeCloseTo(0.1)
    expect(change(5, 0)).toBeNull()
    expect(change(5, null)).toBeNull()
  })
})

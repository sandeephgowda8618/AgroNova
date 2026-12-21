import i18n from 'i18next'
import { beforeAll, describe, expect, it } from 'vitest'
import { confidenceBand, humanClass, retakeTip, statusLabel } from './diagnosis'

beforeAll(() => i18n.init({ lng: 'en', resources: { en: { translation: {} } }, keySeparator: false, nsSeparator: false }))

describe('diagnosis helpers', () => {
  it('gives a tip for every quality reason and none for unknown ones', () => {
    for (const r of ['TOO_SMALL', 'TOO_DARK', 'TOO_BRIGHT', 'BLURRED', 'NOT_A_LEAF']) expect(retakeTip(r, i18n.t)).toBeTruthy()
    expect(retakeTip('OTHER', i18n.t)).toBeNull()
    expect(retakeTip(null, i18n.t)).toBeNull()
  })
  it('humanises class codes', () => {
    expect(humanClass('TOMATO__LATE_BLIGHT')).toBe('Late blight')
    expect(humanClass('HEALTHY')).toBe('Healthy')
    expect(humanClass(null)).toBe('')
  })
  it('bands confidence at 0.85 and 0.6', () => {
    expect([0.9, 0.85, 0.7, 0.6, 0.59, null].map(confidenceBand)).toEqual(['high', 'high', 'medium', 'medium', 'low', 'low'])
  })
  it('labels statuses and passes unknown ones through', () => {
    expect(statusLabel('healthy', i18n.t)).toBe('Looks healthy')
    expect(statusLabel('new_state', i18n.t)).toBe('new_state')
  })
})

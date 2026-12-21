import { describe, expect, it } from 'vitest'
import en from './locales/en.json'
import hi from './locales/hi.json'
import kn from './locales/kn.json'
import ta from './locales/ta.json'
import te from './locales/te.json'

// NFR-PLT-USE-001: no untranslated strings. scripts/i18n-extract.mjs --check also runs before every build.
const vars = (s: string) => [...s.matchAll(/\{\{\s*(\w+)\s*\}\}/g)].map((m) => m[1]).sort()

describe.each([['hi', hi], ['kn', kn], ['te', te], ['ta', ta]] as const)('%s locale', (_lang, loc) => {
  const strings = loc as unknown as Record<string, unknown>
  it('translates every English key, with the same placeholders', () => {
    for (const [k, v] of Object.entries(en)) {
      expect(typeof strings[k], k).toBe('string')
      expect((strings[k] as string).trim(), k).not.toBe('')
      expect(vars(strings[k] as string), k).toEqual(vars(v))
    }
  })
  it('has no keys that the app no longer uses', () => {
    expect(Object.keys(strings).filter((k) => !k.startsWith('_') && !(k in en))).toEqual([])
  })
  it('is marked as pending native review until someone signs it off', () => {
    expect((strings._meta as { review: string }).review).toMatch(/pending|approved/)
  })
})

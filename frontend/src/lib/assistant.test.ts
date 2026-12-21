import { describe, expect, it } from 'vitest'
import { reduceTurn, splitCitations, type TurnState } from './assistant'

const base: TurnState = { key: 'k', question: '', mode: 'voice', answer: '', citations: [], streaming: true }

describe('reduceTurn', () => {
  it('applies a voice turn stream end to end', () => {
    let t = reduceTurn(base, 'meta', { turn_id: 't1', transcript: 'when to water', transcript_confidence: 0.9 })
    expect(t).toMatchObject({ turnId: 't1', question: 'when to water', transcriptConfidence: 0.9, needsConfirmation: false })
    t = reduceTurn(t, 'token', { text: 'Water ' })
    t = reduceTurn(t, 'token', { text: 'in the evening [1].', untranslated: true })
    const c = { index: 1, title: 'ICAR', source: 's', url: null }
    t = reduceTurn(t, 'citation', c)
    t = reduceTurn(t, 'citation', c)
    t = reduceTurn(t, 'done', { outcome: 'answered' })
    expect(t).toMatchObject({ answer: 'Water in the evening [1].', untranslated: true, streaming: false, outcome: 'answered', turnId: 't1' })
    expect(t.citations).toHaveLength(1)
  })
  it('keeps the typed question for text turns and flags confirmation', () => {
    const t = reduceTurn({ ...base, mode: 'text', question: 'typed' }, 'meta', { turn_id: 't', transcript: 'heard', needs_confirmation: true })
    expect(t.question).toBe('typed')
    expect(t.needsConfirmation).toBe(true)
  })
  it('records fallbacks, errors and ignores unknown events', () => {
    const f = reduceTurn(base, 'fallback', { reason: 'LOW_SUPPORT', message: 'Ask an expert', sources: [] })
    expect(f.fallback).toEqual({ reason: 'LOW_SUPPORT', message: 'Ask an expert', sources: [] })
    expect(reduceTurn(base, 'error', { error: { message: 'boom' } })).toMatchObject({ error: 'boom', streaming: false })
    expect(reduceTurn(base, 'error', { error: { code: 'PLT_SERVICE_UNAVAILABLE', message: 'x' } }).errorCode)
      .toBe('PLT_SERVICE_UNAVAILABLE')
    expect(reduceTurn(base, 'error', {}).error).toBe('error')
    expect(reduceTurn(base, 'whatever', {})).toBe(base)
  })
})

describe('splitCitations', () => {
  it('splits text around [n] markers', () => {
    expect(splitCitations('Use neem [1] or copper [12].')).toEqual([{ text: 'Use neem ' }, { ref: 1 }, { text: ' or copper ' }, { ref: 12 }, { text: '.' }])
    expect(splitCitations('[2]')).toEqual([{ ref: 2 }])
    expect(splitCitations('')).toEqual([])
  })
})

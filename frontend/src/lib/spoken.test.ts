import { describe, expect, it, vi } from 'vitest'
import { SpokenPlayer, type SpokenDeps, type SpokenState } from './spoken'

function fakeAudio(log: string[]) {
  return (url: string) => {
    const el = {
      onended: null as null | (() => void),
      onerror: null as null | (() => void),
      play: vi.fn(async () => { log.push(`play ${url}`); setTimeout(() => el.onended?.(), 5) }),
      pause: vi.fn(() => log.push(`pause ${url}`)),
    }
    return el as unknown as HTMLAudioElement
  }
}

function deps(parts: number, log: string[], fail?: number, failTimes = Infinity): SpokenDeps {
  let failed = 0
  return {
    retryDelayMs: 1,
    fetchPart: vi.fn(async (n: number) => {
      log.push(`fetch ${n}`)
      if (n === fail && failed++ < failTimes) throw new Error('503')
      return { media_id: `m${n}`, part: n, parts }
    }),
    objectUrl: async (id) => `blob:${id}`,
    makeAudio: fakeAudio(log),
    revoke: (u) => log.push(`revoke ${u}`),
  }
}

describe('SpokenPlayer (AGN-DOC-15 §8: one chunk at a time)', () => {
  it('plays every part in order, fetching the next while the current one plays', async () => {
    const log: string[] = []
    const states: SpokenState[] = []
    await new SpokenPlayer(deps(3, log), (s) => states.push(s)).play()
    expect(log.filter((l) => l.startsWith('play'))).toEqual(['play blob:m0', 'play blob:m1', 'play blob:m2'])
    expect(log.indexOf('fetch 1')).toBeLessThan(log.indexOf('play blob:m1')) // read ahead
    expect(log.indexOf('fetch 1')).toBeGreaterThan(log.indexOf('fetch 0'))
    expect(states[0]).toBe('loading')
    expect(states.at(-1)).toBe('idle')
    expect(log.filter((l) => l.startsWith('revoke'))).toHaveLength(3) // object URLs released
  })

  it('stops on request and fetches nothing more', async () => {
    const log: string[] = []
    const d = deps(5, log)
    const p = new SpokenPlayer(d, () => undefined)
    const done = p.play()
    await new Promise((r) => setTimeout(r, 1))
    p.stop()
    await done
    expect(log.filter((l) => l.startsWith('play')).length).toBeLessThanOrEqual(1)
    expect((d.fetchPart as ReturnType<typeof vi.fn>).mock.calls.length).toBeLessThanOrEqual(2)
  })

  it('plays the signed URL when the server gives one', async () => {
    const log: string[] = []
    const d = deps(2, log)
    d.fetchPart = vi.fn(async (n: number) => ({ media_id: `m${n}`, part: n, parts: 2, audio_url: `https://s/${n}` }))
    await new SpokenPlayer(d, () => undefined).play()
    expect(log.filter((l) => l.startsWith('play'))).toEqual(['play https://s/0', 'play https://s/1'])
    expect(log.some((l) => l.startsWith('revoke'))).toBe(false)
  })

  it('asks again for a part that fails while the model is loading', async () => {
    const log: string[] = []
    const states: SpokenState[] = []
    await new SpokenPlayer(deps(2, log, 0, 1), (s) => states.push(s)).play()
    expect(log.filter((l) => l === 'fetch 0')).toHaveLength(2)
    expect(log.filter((l) => l.startsWith('play'))).toEqual(['play blob:m0', 'play blob:m1'])
    expect(states.at(-1)).toBe('idle')
  })

  it('reports an error when a part cannot be fetched', async () => {
    const log: string[] = []
    const states: SpokenState[] = []
    await new SpokenPlayer(deps(3, log, 1), (s) => states.push(s)).play()
    expect(states.at(-1)).toBe('error')
    expect(log).toContain('play blob:m0') // the part already fetched still played
  })
})

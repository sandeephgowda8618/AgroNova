/**
 * Spoken answers and guidance, one short chunk at a time (AGN-DOC-15 §8, RC-035): chunk N plays while chunk N+1
 * is fetched, so the farmer hears the start in a few seconds instead of waiting for the whole recording.
 * API-04-006 and API-08-004 answer `?part=N` with that chunk's media and how many parts there are. The chunk is
 * played from its signed `audio_url` (AGN-DOC-15 §8): the recording belongs to the platform, so it cannot be read
 * through the farmer's own media route.
 */
export type SpokenPart = {
  media_id: string; part: number; parts: number; duration_s?: number; text?: string; audio_url?: string
}
export type SpokenState = 'idle' | 'loading' | 'playing' | 'error'

export interface SpokenDeps {
  fetchPart: (part: number) => Promise<SpokenPart>
  objectUrl: (mediaId: string) => Promise<string>
  makeAudio?: (url: string) => HTMLAudioElement
  revoke?: (url: string) => void
  /** A part that fails is asked for again: on a cold start the server goes on loading the model and finishing the
   *  part after the first request times out, so a retry a little later finds it ready. */
  retries?: number
  retryDelayMs?: number
}

type Loaded = { part: SpokenPart; url: string }

export class SpokenPlayer {
  private stopped = false
  private current: HTMLAudioElement | null = null
  private finishCurrent: (() => void) | null = null
  private readonly urls: string[] = []
  private readonly deps: SpokenDeps
  private readonly onState: (s: SpokenState) => void

  constructor(deps: SpokenDeps, onState: (s: SpokenState) => void) {
    this.deps = deps
    this.onState = onState
  }

  async play(): Promise<void> {
    this.stopped = false
    this.onState('loading')
    try {
      let next: Promise<Loaded> | null = this.load(0)
      while (next) {
        const { part, url }: Loaded = await next
        if (this.stopped) return
        next = part.part + 1 < part.parts ? this.load(part.part + 1) : null // read ahead while this one plays
        next?.catch(() => undefined) // reported when it is awaited
        await this.playOne(url)
        if (this.stopped) return
      }
      this.onState('idle')
    } catch {
      if (!this.stopped) this.onState('error')
    } finally {
      this.urls.splice(0).forEach((u) => (this.deps.revoke ?? URL.revokeObjectURL)(u))
    }
  }

  stop(): void {
    this.stopped = true
    this.current?.pause()
    this.finishCurrent?.()
    this.onState('idle')
  }

  private async load(n: number): Promise<Loaded> {
    const part = await this.fetchWithRetry(n)
    if (part.audio_url) return { part, url: part.audio_url }
    const url = await this.deps.objectUrl(part.media_id)
    this.urls.push(url) // object URLs are ours to revoke; signed URLs are not
    return { part, url }
  }

  private async fetchWithRetry(n: number): Promise<SpokenPart> {
    const retries = this.deps.retries ?? 2
    for (let attempt = 0; ; attempt++) {
      try {
        return await this.deps.fetchPart(n)
      } catch (err) {
        if (attempt >= retries || this.stopped) throw err
        await new Promise((r) => setTimeout(r, this.deps.retryDelayMs ?? 2_000))
      }
    }
  }

  private playOne(url: string): Promise<void> {
    const el = (this.deps.makeAudio ?? ((u: string) => new Audio(u)))(url)
    this.current = el
    return new Promise<void>((resolve, reject) => {
      this.finishCurrent = resolve
      el.onended = () => resolve()
      el.onerror = () => reject(new Error('audio playback failed'))
      el.play().then(() => { if (!this.stopped) this.onState('playing') }, reject)
    })
  }
}

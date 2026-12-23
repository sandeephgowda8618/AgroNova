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
  /** A part that is not ready is asked for again. Speech is generated on CPU several times slower than it plays
   *  (RC-047: ~15 s for a 3 s sentence), and the server finishes a part after a request for it times out, so a later
   *  request finds it ready. Only "unavailable" (503) and network failures are retried, for up to waitMs per part;
   *  anything else (not found, forbidden) fails at once. */
  waitMs?: number
  endMarginS?: number // a clip that has not ended this long after its length is passed over (RC-048)
  retryDelayMs?: number
  now?: () => number
}

/** Worth asking again: the part is still being generated, or the request never reached the server. */
export function pending(err: unknown): boolean {
  const status = (err as { status?: number } | null)?.status
  return status === undefined || status === 503 || status === 504 || status === 429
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
        await this.playOne(url, part.duration_s)
        if (this.stopped) return
        if (next) this.onState('loading') // "Preparing audio…" until the next part is ready, then playing again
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
    const now = this.deps.now ?? Date.now
    const until = now() + (this.deps.waitMs ?? 120_000)
    for (;;) {
      try {
        return await this.deps.fetchPart(n)
      } catch (err) {
        if (this.stopped || !pending(err) || now() >= until) throw err
        await new Promise((r) => setTimeout(r, this.deps.retryDelayMs ?? 3_000))
      }
    }
  }

  private playOne(url: string, durationS?: number): Promise<void> {
    const el = (this.deps.makeAudio ?? ((u: string) => new Audio(u)))(url)
    this.current = el
    return new Promise<void>((resolve, reject) => {
      // RC-048: a clip that never reports its end (seen in desktop Chrome on a repeated recording) must not hold up
      // the rest of the answer: after its length and a margin, the next part plays
      const guard = durationS ? setTimeout(() => { el.pause(); resolve() },
        (durationS + (this.deps.endMarginS ?? 5)) * 1000) : undefined
      const done = () => { clearTimeout(guard); resolve() }
      this.finishCurrent = done
      el.onended = done
      el.onerror = () => { clearTimeout(guard); reject(new Error('audio playback failed')) }
      el.play().then(() => { if (!this.stopped) this.onState('playing') }, (e) => { clearTimeout(guard); reject(e) })
    })
  }
}

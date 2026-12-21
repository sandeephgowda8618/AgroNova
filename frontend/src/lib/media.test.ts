import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { sessionFromToken, setSession } from './api'
import { fitWithin, mediaObjectUrl, upload } from './media'

class FakeXHR {
  static status = 200
  static last: FakeXHR
  method = ''
  url = ''
  headers: Record<string, string> = {}
  status = 0
  body: unknown
  upload: { onprogress: ((e: { lengthComputable: boolean; loaded: number; total: number }) => void) | null } = { onprogress: null }
  onload: (() => void) | null = null
  onerror: (() => void) | null = null
  constructor() { FakeXHR.last = this }
  open(m: string, u: string) { this.method = m; this.url = u }
  setRequestHeader(k: string, v: string) { this.headers[k] = v }
  send(b: unknown) {
    this.body = b
    this.upload.onprogress?.({ lengthComputable: true, loaded: 5, total: 10 })
    this.status = FakeXHR.status
    queueMicrotask(() => this.onload?.())
  }
}

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
let fetchMock: ReturnType<typeof vi.fn>

beforeEach(() => {
  FakeXHR.status = 200
  fetchMock = vi.fn(async (url: string) => url.endsWith('/complete')
    ? json(200, { media_id: 'm1', content_type: 'audio/webm', size_bytes: 3 })
    : json(201, { upload_id: 'up1', upload_url: 'http://minio/b/k?sig', method: 'PUT', headers: { 'Content-Type': 'audio/webm' } }))
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('XMLHttpRequest', FakeXHR)
  setSession(sessionFromToken({ access_token: 't', expires_in: 900, user_id: 'u', roles: ['farmer'] }))
})
afterEach(() => { vi.unstubAllGlobals(); setSession(null) })

describe('fitWithin', () => {
  it('scales the longest side down to the limit and never up', () => {
    expect(fitWithin(4000, 3000)).toEqual({ width: 1600, height: 1200 })
    expect(fitWithin(1000, 3200, 1600)).toEqual({ width: 500, height: 1600 })
    expect(fitWithin(800, 600)).toEqual({ width: 800, height: 600 })
  })
})

describe('upload', () => {
  it('starts, PUTs to the presigned URL with its headers, reports progress and completes', async () => {
    const progress: number[] = []
    const out = await upload(new Blob(['abc'], { type: 'audio/webm' }), 'voice_note', (f) => progress.push(f))
    expect(out.media_id).toBe('m1')
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ purpose: 'voice_note', content_type: 'audio/webm', size: 3 })
    expect(FakeXHR.last).toMatchObject({ method: 'PUT', url: 'http://minio/b/k?sig', headers: { 'Content-Type': 'audio/webm' } })
    expect(fetchMock.mock.calls[1][0]).toBe('/api/v1/media/uploads/up1/complete')
    expect(progress).toEqual([0.5, 1])
  })
  it('fails when the storage PUT is rejected', async () => {
    FakeXHR.status = 403
    await expect(upload(new Blob(['abc'], { type: 'audio/webm' }), 'voice_note')).rejects.toThrow('upload failed (403)')
  })
  it('sends images unchanged where the browser cannot decode them', async () => {
    await upload(new Blob(['img'], { type: 'image/png' }), 'diagnosis_image')
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).content_type).toBe('image/png')
  })
})

describe('mediaObjectUrl', () => {
  it('fetches the media with the token and returns an object URL', async () => {
    fetchMock.mockResolvedValue(new Response(new Blob(['x'], { type: 'image/jpeg' })))
    const create = vi.fn(() => 'blob:1')
    vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: create }))
    expect(await mediaObjectUrl('m9')).toBe('blob:1')
    expect(fetchMock.mock.calls[0][0]).toBe('/api/v1/media/m9')
  })
})

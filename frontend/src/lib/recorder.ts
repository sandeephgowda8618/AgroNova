import { useCallback, useEffect, useRef, useState } from 'react'

export const MAX_SECONDS = 60

function pickMime(): string | undefined {
  if (typeof MediaRecorder === 'undefined') return undefined
  // BR-VOX-001 accepts WebM + Opus, WAV + PCM and M4A + AAC (AGN-DOC-15 §3); Ogg is not among them
  return ['audio/webm;codecs=opus', 'audio/mp4'].find((m) => MediaRecorder.isTypeSupported(m))
}

/** Microphone capture with a hard length cap; returns the recording as a Blob. */
export function useRecorder() {
  const [state, setState] = useState<'idle' | 'recording' | 'denied' | 'unsupported'>(
    typeof navigator !== 'undefined' && 'mediaDevices' in navigator && typeof MediaRecorder !== 'undefined' ? 'idle' : 'unsupported')
  const [seconds, setSeconds] = useState(0)
  const rec = useRef<MediaRecorder | null>(null)
  const chunks = useRef<Blob[]>([])
  const resolver = useRef<((b: Blob | null) => void) | null>(null)
  const tick = useRef<ReturnType<typeof setInterval> | null>(null)

  const cleanup = () => {
    if (tick.current) clearInterval(tick.current)
    rec.current?.stream.getTracks().forEach((t) => t.stop())
    rec.current = null
  }
  useEffect(() => cleanup, [])

  const start = useCallback(async (): Promise<Blob | null> => {
    let stream: MediaStream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
    } catch {
      setState('denied')
      return null
    }
    const mime = pickMime()
    const r = new MediaRecorder(stream, mime ? { mimeType: mime } : undefined)
    rec.current = r
    chunks.current = []
    r.ondataavailable = (e) => e.data.size && chunks.current.push(e.data)
    const done = new Promise<Blob | null>((resolve) => { resolver.current = resolve })
    r.onstop = () => {
      const blob = chunks.current.length ? new Blob(chunks.current, { type: r.mimeType || mime || 'audio/webm' }) : null
      cleanup()
      setState('idle')
      resolver.current?.(blob)
    }
    r.start(250)
    setSeconds(0)
    setState('recording')
    tick.current = setInterval(() => setSeconds((s) => {
      if (s + 1 >= MAX_SECONDS && r.state === 'recording') r.stop()
      return s + 1
    }), 1000)
    return done
  }, [])

  const stop = useCallback(() => {
    if (rec.current?.state === 'recording') rec.current.stop()
  }, [])

  const cancel = useCallback(() => {
    chunks.current = []
    stop()
  }, [stop])

  return { state, seconds, start, stop, cancel }
}

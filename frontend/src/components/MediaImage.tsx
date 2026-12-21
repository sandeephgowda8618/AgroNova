import { useEffect, useState } from 'react'
import { mediaObjectUrl } from '@/lib/media'

/** Media is served through short-lived signed URLs that need the bearer token (API-15-003). */
export function MediaImage({ id, alt, className }: { id: string; alt: string; className?: string }) {
  const [src, setSrc] = useState<string | null>(null)
  useEffect(() => {
    let url: string | null = null
    let live = true
    mediaObjectUrl(id).then((u) => { url = u; if (live) setSrc(u) }).catch(() => undefined)
    return () => { live = false; if (url) URL.revokeObjectURL(url) }
  }, [id])
  return src ? <img src={src} alt={alt} className={className} loading="lazy" /> : <div className={`animate-pulse bg-ash ${className ?? ''}`} aria-hidden />
}

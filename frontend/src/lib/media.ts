/** Media intake (API-15-001…003): start → PUT to the signed URL → complete. Images are compressed on the device
 *  before upload (NFR-PLT-USE-005): longest side ≤ 1600 px, JPEG quality 0.82. */
import { api, request } from './api'

export type Purpose = 'diagnosis_image' | 'community_image' | 'message_image' | 'voice_note' | 'assistant_audio'
  | 'verification_document' | 'dealer_photo'

interface StartOut {
  upload_id: string
  upload_url: string
  method: string
  headers: Record<string, string>
}

export interface MediaOut {
  media_id: string
  content_type: string
  size_bytes: number
}

export const MAX_SIDE = 1600

export function fitWithin(w: number, h: number, max = MAX_SIDE): { width: number; height: number } {
  const scale = Math.min(1, max / Math.max(w, h))
  return { width: Math.round(w * scale), height: Math.round(h * scale) }
}

export async function compressImage(file: Blob, max = MAX_SIDE, quality = 0.82): Promise<Blob> {
  if (!file.type.startsWith('image/') || typeof createImageBitmap === 'undefined') return file
  const bitmap = await createImageBitmap(file)
  const { width, height } = fitWithin(bitmap.width, bitmap.height, max)
  const canvas = new OffscreenCanvas(width, height)
  canvas.getContext('2d')!.drawImage(bitmap, 0, 0, width, height)
  bitmap.close()
  const out = await canvas.convertToBlob({ type: 'image/jpeg', quality })
  return out.size < file.size ? out : file
}

export async function upload(file: Blob, purpose: Purpose, onProgress?: (fraction: number) => void): Promise<MediaOut> {
  const body = purpose.endsWith('_image') || purpose === 'dealer_photo' ? await compressImage(file) : file
  const start = await api.post<StartOut>('media/uploads', { purpose, content_type: body.type || 'application/octet-stream', size: body.size })
  await new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open(start.method || 'PUT', start.upload_url)
    Object.entries(start.headers ?? {}).forEach(([k, v]) => xhr.setRequestHeader(k, v))
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(e.loaded / e.total)
    xhr.onload = () => (xhr.status < 300 ? resolve() : reject(new Error(`upload failed (${xhr.status})`)))
    xhr.onerror = () => reject(new Error('upload failed'))
    xhr.send(body)
  })
  onProgress?.(1)
  return api.post<MediaOut>(`media/uploads/${start.upload_id}/complete`)
}

/** API-15-003 answers with a 302 to a short-lived signed URL; fetch it with the token and hand back an object URL. */
export async function mediaObjectUrl(mediaId: string): Promise<string> {
  const res = await request<Response>(`media/${mediaId}`, { raw: true })
  return URL.createObjectURL(await res.blob())
}

import { describe, expect, it } from 'vitest'
import { ApiError } from '@/lib/api'
import { errorMessage } from './ui'

const t = ((_key: string, fallback: string) => fallback) as never

describe('errorMessage: COM_LIMIT_EXCEEDED (BR-COM-001)', () => {
  it('is the daily limit only when the server says so (429)', () => {
    expect(errorMessage(new ApiError('COM_LIMIT_EXCEEDED', 'You can create 10 posts a day.', 429), t))
      .toMatch(/today's limit/)
  })

  it('names the field rule otherwise (422), instead of telling a farmer to come back tomorrow', () => {
    const tags = new ApiError('COM_LIMIT_EXCEEDED', 'Check the highlighted fields.', 422,
      [{ field: 'crop_codes', reason: 'ONE_TO_FIVE_TAGS' }])
    expect(errorMessage(tags, t)).toBe('Choose one to five crops.')
    const long = new ApiError('COM_LIMIT_EXCEEDED', 'Check the highlighted fields.', 422,
      [{ field: 'body', reason: 'LENGTH_1_5000' }])
    expect(errorMessage(long, t)).toMatch(/too long/)
  })
})

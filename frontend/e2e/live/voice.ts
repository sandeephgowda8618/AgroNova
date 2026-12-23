import { expect, test } from '@playwright/test'
import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { FARMER, looksRight, signIn, tr } from './support'

// VOX: the spoken question is played as Chrome's fake microphone (tools/seed_dev.py makes the files on macOS).
// Chrome takes the file at launch, so each language has its own spec file with a top-level test.use.
export const voiceFile = (lang: 'en' | 'hi') =>
  fileURLToPath(new URL(`../../../tests/load/fixtures/question-${lang}.wav`, import.meta.url))

export const voiceLaunch = (lang: 'en' | 'hi') => ({
  launchOptions: { args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream',
    `--use-file-for-fake-audio-capture=${voiceFile(lang)}`] },
})

export function voiceJourney(lang: 'en' | 'hi', expected: RegExp): void {
  test(`VOX: ask by voice, confirm the transcript, get an answer (${lang})`, async ({ page }) => {
    test.skip(!existsSync(voiceFile(lang)), 'run tools/seed_dev.py on macOS for the voice files')
    test.setTimeout(360_000) // the whole answer is listened to; English is spoken by Parler-TTS (RC-047)
    await signIn(page, FARMER[lang].mobile, lang)
    await page.goto('/assistant?voice=1')
    const stop = page.getByRole('button', { name: tr(lang, 'assistant.stopRecording', 'Stop and send') })
    await expect(stop).toBeVisible()
    await page.waitForTimeout(5_000) // the question is about 3 s, after a second of silence
    await stop.click()
    // BR-VOX-002: below 0.70 confidence the farmer confirms or edits the transcript; above it the question goes
    // straight on and the transcript is shown as what was asked. Either way the words must be the right ones.
    const confirm = page.locator('input[id^="confirm-"]')
    const asked = page.locator('ol[aria-live]').getByText(expected).first()
    await expect(confirm.or(asked)).toBeVisible({ timeout: 90_000 })
    if (await confirm.isVisible()) {
      await expect(confirm).toHaveValue(expected)
      await page.getByRole('button', { name: tr(lang, 'assistant.confirmAsk', 'Yes, ask this') }).click()
    }
    await expect(page.locator('li[id^="cite-"]').first()).toBeVisible({ timeout: 120_000 })
    await looksRight(page, lang)
    // FR-VOX-004: the answer is read aloud. The first chunk was prepared while the answer was written (RC-035), so
    // playback starts well inside the 25 s cold-load target (AGN-DOC-15 §12).
    const listen = page.getByRole('button', { name: tr(lang, 'assistant.listen', 'Listen') }).last()
    const played = new Set<number>()
    let parts = 0
    page.on('response', async (r) => {
      if (!/\/assistant\/turns\/[^/]+\/audio/.test(r.url()) || !r.ok()) return
      const body = await r.json().catch(() => null)
      if (body) { played.add(body.part); parts = body.parts }
    })
    await listen.click()
    await expect(page.locator('button[aria-pressed="true"]').filter({ hasText: tr(lang, 'assistant.stop', 'Stop') }))
      .toBeVisible({ timeout: 25_000 })
    // RC-047: the whole answer is read, not only its first chunk: every part is fetched, and the player comes back to
    // Listen by itself when the last one ends (a part still being made is waited for, not reported as an error)
    await expect.poll(() => parts > 0 && played.size === parts, { timeout: 240_000 }).toBe(true)
    await expect(page.locator('button[aria-pressed="true"]')).toHaveCount(0, { timeout: 60_000 })
    await expect(page.getByText(tr(lang, 'assistant.audioUnavailable', 'Audio is not available right now.'))).toHaveCount(0)
  })
}

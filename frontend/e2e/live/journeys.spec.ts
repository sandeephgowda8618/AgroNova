import { expect, test } from '@playwright/test'
import { readdirSync, existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { DEALER, FARMER, PASSWORD, SCRIPT, anonSlot, exact, looksRight, signIn, signUp, tr } from './support'

// TS-05 (AGN-DOC-22 §5): one journey per use-case group, on the real stack, in English and one other language.
const ROOT = fileURLToPath(new URL('../../../', import.meta.url))
const leafDir = `${ROOT}ml/data/prepared/val`
const LEAF = existsSync(leafDir)
  ? (() => { const d = readdirSync(leafDir).find((c) => c.startsWith('Tomato___Early')) ?? readdirSync(leafDir)[0]
    return `${leafDir}/${d}/${readdirSync(`${leafDir}/${d}`).find((f) => /\.jpe?g$/i.test(f))}` })()
  : null

for (const lang of ['en', 'kn'] as const) {
  const farmer = FARMER[lang]

  test.describe(`${lang}`, () => {
    test(`IDN: create an account in ${lang} and land on home`, async ({ page }) => {
      await anonSlot(page)
      await page.goto('/register')
      const chip = page.locator(`button[lang="${lang}"]`)
      await chip.click()
      await expect(page.locator('html')).toHaveAttribute('lang', lang)
      await page.locator('#name').fill(`E2E ${lang} farmer`)
      await page.locator('#contact').fill(`+9196${String(Date.now()).slice(-8)}`)
      await page.locator('#new-password').fill(PASSWORD)
      await page.getByRole('button', { name: tr(lang, 'auth.createAccount', 'Create an account') }).click()
      await expect(page.getByRole('heading', { level: 1 })).toContainText('E2E') // greets by first name, once the profile exists
      await looksRight(page, lang)
    })

    test(`AST: a typed question gets an answer with its sources (${lang})`, async ({ page }) => {
      await signIn(page, farmer.mobile, lang)
      await page.goto('/assistant')
      // questions the official guides answer (RC-048); the Kannada one needs the glossary's ತುಕ್ಕು ರೋಗ = common rust
      const q = lang === 'en' ? 'How much fertilizer should I give for hybrid tomato?'
        : 'ಮೆಕ್ಕೆಜೋಳದಲ್ಲಿ ತುಕ್ಕು ರೋಗವನ್ನು ಹೇಗೆ ನಿಯಂತ್ರಿಸುವುದು?'
      await page.getByRole('textbox').fill(q)
      await page.getByRole('button', { name: exact(tr(lang, 'assistant.send', 'Send')) }).click()
      await expect(page.locator('li[id^="cite-"]').first()).toBeVisible({ timeout: 120_000 })
      // cited from the official guides loaded by tools/load_knowledge.py (RC-045, RC-048: test documents retired)
      await expect(page.locator('li[id^="cite-"]').first()).toContainText(/Crop Production Guide|Package of Practices/)
      // the answer itself is in the farmer's language, not the English fallback (FR-AST-001, FR-VOX-003)
      await expect(page.getByText(tr(lang, 'assistant.untranslated', 'Translation was not available'))).toHaveCount(0)
      await expect(page.locator('ol[aria-live] p.prose-measure').first()).toContainText(SCRIPT[lang])
      await looksRight(page, lang)
    })

    test(`DIS: a leaf photo gets a diagnosis (${lang})`, async ({ page }) => {
      test.skip(!LEAF, 'no prepared leaf images (ml/data/prepared/val)')
      await signIn(page, farmer.mobile, lang)
      await page.goto('/diagnose')
      await page.locator('#leaf-photo').setInputFiles(LEAF!)
      await expect(page).toHaveURL(/\/diagnose\/[0-9a-f-]{36}/, { timeout: 90_000 })
      await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
      await looksRight(page, lang)
    })

    test(`MKT: Kolar tomato prices with the forecast (${lang})`, async ({ page }) => {
      await signIn(page, farmer.mobile, lang)
      await page.goto('/prices?crop=tomato')
      const kolar = page.locator('a[href^="/prices/tomato/KA-kolar"]').first()
      await expect(kolar).toBeVisible()
      await kolar.click()
      await expect(page).toHaveURL(/\/prices\/tomato\/KA-kolar/)
      await expect(page.locator('svg[role="img"]').first()).toBeVisible()
      await page.getByRole('button', {
        name: `${tr(lang, 'prices.showTable', 'Show as table')}: ${tr(lang, 'prices.tableLabel', 'Price table')}` }).click()
      await expect(page.getByRole('region', { name: tr(lang, 'prices.tableLabel', 'Price table') }).getByRole('table'))
        .toBeVisible()
      await looksRight(page, lang)
    })

    test(`COM: ask the community and see the post (${lang})`, async ({ page }) => {
      await signUp(page, lang) // a fresh account: posting is limited per account per day (BR-COM)
      await page.goto('/community/new')
      const title = `${lang === 'en' ? 'Yellow spots on tomato leaves' : 'ಟೊಮೇಟೊ ಎಲೆಗಳ ಮೇಲೆ ಹಳದಿ ಚುಕ್ಕೆಗಳು'} ${Date.now()}`
      await page.locator('#post-title').fill(title)
      await page.locator('#post-body').fill(lang === 'en' ? 'Started last week after rain. Lower leaves first.'
        : 'ಮಳೆಯ ನಂತರ ಕಳೆದ ವಾರ ಶುರುವಾಯಿತು. ಮೊದಲು ಕೆಳಗಿನ ಎಲೆಗಳು.')
      await page.locator('fieldset button.chip').first().click() // tag a crop (BR-COM-001: one to five)
      await page.getByRole('button', { name: tr(lang, 'community.post', 'Post question') }).click()
      await expect(page).toHaveURL(/\/community\/[0-9a-f-]{36}/)
      await expect(page.getByText(title)).toBeVisible()
      await looksRight(page, lang)
      // remove it again (BR-COM-003), so test posts never pile up in the feed farmers see
      page.once('dialog', (d) => void d.accept())
      await page.getByRole('button', { name: exact(tr(lang, 'common.delete', 'Delete')) }).click()
      await expect(page).toHaveURL(/\/community$/)
    })

    test(`DLR: find the Kolar dealer on the map and list (${lang})`, async ({ page }) => {
      await signIn(page, farmer.mobile, lang)
      await page.goto('/dealers')
      // near the browser's own position (Kolar, playwright.live.config.ts), not a location saved in the profile
      await page.getByRole('button', { name: exact(tr(lang, 'dealers.useLocation', 'Use my current location')) }).click()
      const dealer = page.getByRole('link', { name: new RegExp(DEALER.shop.replace(/[()]/g, '\\$&')) }).last()
      await expect(dealer).toBeVisible()
      await expect(page.locator('.leaflet-container')).toBeVisible()
      await dealer.click()
      await expect(page.getByRole('heading', { level: 1 })).toContainText('Sri Ganesh')
      await looksRight(page, lang)
    })

    test(`MSG: farmer and dealer chat in real time (${lang})`, async ({ page, browser }) => {
      await signIn(page, farmer.mobile, lang)
      await page.goto('/dealers')
      await page.getByRole('button', { name: exact(tr(lang, 'dealers.useLocation', 'Use my current location')) }).click()
      await page.getByRole('link', { name: /Sri Ganesh Agro Centre/ }).last().click()
      await page.getByRole('button', { name: tr(lang, 'dealers.startChat', 'Start a chat') }).click()
      await expect(page).toHaveURL(/\/chats\/[0-9a-f-]{36}/)
      const hello = `${lang === 'en' ? 'Do you have tomato seed?' : 'ಟೊಮೇಟೊ ಬೀಜ ಇದೆಯೇ?'} ${Date.now()}`
      await page.locator('#message').fill(hello)
      await page.getByRole('button', { name: exact(tr(lang, 'assistant.send', 'Send')) }).click()
      await expect(page.getByText(hello)).toBeVisible()

      const dealerCtx = await browser.newContext({ baseURL: 'http://localhost:4174', serviceWorkers: 'block' })
      const dp = await dealerCtx.newPage()
      try {
        await signIn(dp, DEALER.mobile)
        await dp.goto(page.url().replace(/^https?:\/\/[^/]+/, ''))
        await expect(dp.getByText(hello)).toBeVisible()
        const reply = `Yes, Arka Rakshak is in stock ${Date.now()}`
        await dp.locator('#message').fill(reply)
        await dp.getByRole('button', { name: exact(tr('en', 'assistant.send', 'Send')) }).click()
        await expect(page.getByText(reply)).toBeVisible() // delivered over the farmer's socket, no reload
      } finally {
        await dealerCtx.close()
      }
      await looksRight(page, lang)
    })
  })
}

import { type BrowserContext, type Page, expect } from '@playwright/test'
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'

export type Lang = 'en' | 'hi' | 'kn' | 'te' | 'ta'
const here = fileURLToPath(new URL('.', import.meta.url))
const locales: Record<string, Record<string, string>> = Object.fromEntries(
  ['en', 'hi', 'kn', 'te', 'ta'].map((l) => [l, JSON.parse(readFileSync(`${here}/../../src/i18n/locales/${l}.json`, 'utf8'))]))

/** The exact string a user of that language sees: the app's own catalogue, then the code default. */
export function tr(lang: Lang, key: string, fallback?: string, vars: Record<string, string | number> = {}): string {
  const s = locales[lang][key] ?? locales.en[key] ?? fallback ?? key
  return s.replace(/\{\{(\w+)\}\}/g, (_, k) => String(vars[k] ?? ''))
}

export const exact = (s: string) => new RegExp(`^\\s*${s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*$`)
export const SCRIPT: Record<Lang, RegExp> = { en: /[A-Za-z]/, hi: /[\u0900-\u097F]/, kn: /[\u0C80-\u0CFF]/,
  te: /[\u0C00-\u0C7F]/, ta: /[\u0B80-\u0BFF]/ }

// tools/seed_dev.py
export const PASSWORD = 'Krishi-e2e-test-2026'
export const FARMER: Record<'en' | 'kn' | 'hi', { mobile: string; name: string }> = {
  en: { mobile: '+919800000001', name: 'Ravi Kumar' },
  kn: { mobile: '+919800000002', name: 'Lakshmi Devi' },
  hi: { mobile: '+919800000003', name: 'Suresh Yadav' },
}
export const DEALER = { mobile: '+919800000011', shop: 'Sri Ganesh Agro Centre (test)' }

// BR-PLT-001: the gateway allows 30 anonymous requests a minute per IP, counted in fixed minutes. The journeys sign in
// and register often, and the app adds its own anonymous calls (the silent refresh on every load, the JWKS, the
// catalogue), so the suite stays under the limit instead of loosening it: every anonymous call, the browser's
// included, is logged, and a sign-in waits until the last 61 s leave room for it and what the app will add.
// One worker, so module state is shared by the whole run.
const ANON = /\/api\/v1\/(auth\/(login|register|refresh|jwks\.json|password-reset)|catalogue\/(crops|districts))/
const BUDGET = 24
const anonLog: number[] = []
const watched = new WeakSet<BrowserContext>()

export function watchAnon(ctx: BrowserContext): void {
  if (watched.has(ctx)) return
  watched.add(ctx)
  ctx.on('request', (r) => { if (ANON.test(r.url())) anonLog.push(Date.now()) })
}

export async function anonSlot(page: Page, headroom = 4): Promise<void> {
  watchAnon(page.context())
  for (;;) {
    const now = Date.now()
    while (anonLog.length && anonLog[0] < now - 61_000) anonLog.shift()
    if (anonLog.length + headroom <= BUDGET) break
    await new Promise((r) => setTimeout(r, anonLog[0] + 61_000 - now + 50))
  }
  anonLog.push(Date.now()) // page.request calls are not seen by the context listener
}

/** Sign in through the real API from the page's origin: the refresh cookie lands where the app looks for it. */
export async function signIn(page: Page, identifier: string, lang?: Lang): Promise<void> {
  await anonSlot(page)
  const r = await page.request.post('/api/v1/auth/login', { data: { identifier, password: PASSWORD } })
  expect(r.status(), await r.text()).toBe(200)
  await page.goto('/')
  // wait for the session to be restored before navigating again: an aborted refresh spends the single-use refresh
  // token (BR-IDN-003), and the next one is then treated as reuse and signs the user out
  await expect(page.locator('a[href="/assistant"]:visible').first()).toBeVisible()
  if (lang) await expect(page.locator('html')).toHaveAttribute('lang', lang)
}

/** A new farmer account in the given language, signed in (for journeys limited per account per day). */
export async function signUp(page: Page, lang: Lang): Promise<void> {
  const mobile = `+9195${String(Date.now()).slice(-8)}`
  await anonSlot(page)
  const r = await page.request.post('/api/v1/auth/register', {
    data: { mobile, password: PASSWORD, display_name: `E2E ${lang} poster`, language: lang } })
  expect(r.status(), await r.text()).toBe(201)
  await signIn(page, mobile, lang)
}

/** The page shows the language's script and fits the viewport (NFR-PLT-USE-001, -004). */
export async function looksRight(page: Page, lang: Lang): Promise<void> {
  await expect(page.locator('main')).toContainText(SCRIPT[lang])
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
  expect(overflow, 'horizontal scrolling').toBeLessThanOrEqual(0)
}

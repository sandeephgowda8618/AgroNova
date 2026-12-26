import { expect, test } from '@playwright/test'
import { expectAccessible, mockApi } from './mock'

test.describe('signed out', () => {
  test('sign in: wrong password is explained, right password lands on home', async ({ page }) => {
    await mockApi(page, { signedIn: false })
    await page.goto('/')
    await expect(page).toHaveURL(/\/login/)
    await expectAccessible(page)
    await page.getByLabel(/mobile number or email/i).fill('9876543210')
    await page.getByLabel(/^password/i).fill('wrong-password-1')
    await page.getByRole('button', { name: /sign in/i }).click()
    await expect(page.getByRole('alert')).toContainText(/wrong|incorrect|not match/i)
    await page.getByLabel(/^password/i).fill('correct-horse-battery')
    await page.getByRole('button', { name: /sign in/i }).click()
    await expect(page.getByRole('heading', { level: 1 })).toContainText('Ravi')
  })
})

test.describe('signed in', () => {
  test('home: voice is one tap away (USE-002) and the page is accessible', async ({ page }) => {
    await mockApi(page)
    await page.goto('/')
    await expect(page.getByRole('heading', { level: 1 })).toContainText('Ravi')
    await expectAccessible(page)
    await page.getByRole('link', { name: /tap and speak/i }).click()
    await expect(page).toHaveURL(/\/assistant\?voice=1/)
    // the fake microphone is granted, so recording starts without a second tap
    await expect(page.getByRole('button', { name: /stop and send/i })).toBeVisible()
  })

  test('home fits 360 px without horizontal scrolling (USE-004)', async ({ page }) => {
    await mockApi(page)
    await page.goto('/')
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    expect(overflow).toBeLessThanOrEqual(0)
  })

  test('assistant: a typed question streams an answer with its source', async ({ page }) => {
    await mockApi(page)
    await page.goto('/assistant')
    await page.getByRole('textbox').fill('When should I water tomatoes?')
    // the composer stays on screen: no sideways scrolling at 360 px (USE-004)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
    await page.getByRole('button', { name: /^send$/i }).click()
    await expect(page.getByText(/early in the morning/)).toBeVisible()
    await expect(page.getByRole('link', { name: /source 1/i })).toBeVisible()
    await expect(page.getByText('ICAR-IIHR').first()).toBeVisible()
    await expectAccessible(page)
  })

  test('prices: market list, chart with forecast bands and a table view', async ({ page }) => {
    await mockApi(page)
    await page.goto('/prices')
    await expect(page.getByText('Mysuru APMC').first()).toBeVisible()
    await expectAccessible(page)
    await page.getByText('Mysuru APMC').first().click()
    await expect(page).toHaveURL(/\/prices\/tomato\/MYS/)
    await expect(page.getByText(/seasonal ARIMA/)).toBeVisible()
    await expect(page.locator('svg[role="img"]').first()).toBeVisible()
    await page.getByRole('button', { name: /table/i }).click()
    await expect(page.getByRole('table')).toBeVisible()
    await expectAccessible(page)
  })

  test('community: feed, post with a verified expert answer', async ({ page }) => {
    await mockApi(page)
    await page.goto('/community')
    await page.getByRole('link', { name: /yellow spots on tomato/i }).click()
    await expect(page.getByText(/early blight/)).toBeVisible()
    await expect(page.getByText(/verified/i).first()).toBeVisible()
    await expectAccessible(page)
  })

  test('dealers: map and list, then the dealer page', async ({ page }) => {
  // FR-DLR-005: results as a list and on a map
    await mockApi(page)
    await page.goto('/dealers')
    await expect(page.getByRole('link', { name: /sri ganesh agro centre/i }).last()).toBeVisible()
    await expect(page.locator('.leaflet-container')).toBeVisible()
    await expect(page.getByText(/openstreetmap/i)).toBeVisible()
    await expectAccessible(page)
    await page.getByRole('link', { name: /sri ganesh agro centre/i }).last().click()
    await expect(page.getByText(/genuine seeds/i)).toBeVisible()
    await expectAccessible(page)
  })

  test('chat: history, sending a message over the socket', async ({ page }) => {
    await mockApi(page)
    await page.goto('/chats')
    await page.getByRole('link', { name: /dr\. anand/i }).click()
    await expect(page.getByText('Send me a photo of the leaf').last()).toBeVisible()
    await page.getByLabel(/^message$/i).fill('Sending it now')
    await page.getByRole('button', { name: /^send$/i }).click()
    await expect(page.getByText('Sending it now')).toBeVisible()
    await expectAccessible(page)
  })

  test('notifications and preferences', async ({ page }) => {
    await mockApi(page)
    await page.goto('/notifications')
    await expect(page.getByText(/tomato is above/i)).toBeVisible()
    await expect(page.getByRole('switch', { name: /account security/i })).toBeDisabled()
    await expectAccessible(page)
  })

  test('profile and diagnose pages are accessible', async ({ page }) => {
    await mockApi(page)
    await page.goto('/profile')
    await expect(page.getByLabel(/your name/i)).toHaveValue('Ravi Kumar')
    await expectAccessible(page)
    await page.goto('/diagnose')
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await expectAccessible(page)
  })

  for (const lang of ['hi', 'kn', 'te', 'ta'] as const) {
    test(`renders in ${lang} with no English left in the navigation (USE-001)`, async ({ page }) => {
      await mockApi(page, { language: lang })
      await page.goto('/community')
      await expect(page.locator('html')).toHaveAttribute('lang', lang)
      const nav = page.getByRole('navigation').first()
      await expect(nav).toBeVisible()
      expect(await nav.innerText()).not.toMatch(/\b(Home|Ask|Diagnose|Prices|Community)\b/)
      await expectAccessible(page)
    })
  }
})

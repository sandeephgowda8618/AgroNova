import AxeBuilder from '@axe-core/playwright'
import { expect, type Page, type Route } from '@playwright/test'

/** A small in-browser fake of the gateway: enough data for every screen, shaped like the services' responses. */
const now = new Date('2026-12-21T09:30:00Z')
const iso = (daysAgo = 0) => new Date(now.getTime() - daysAgo * 86400_000).toISOString()
export const ME = 'u-farmer'

export const profile = {
  user_id: ME, display_name: 'Ravi Kumar', language: 'en', state_code: 'KA', district_code: 'KA-MY',
  district_names: { en: 'Mysuru' }, location: { lat: 12.3, lon: 76.64 }, share_exact_location: false,
  land_size_acres: 2.5, roles: ['farmer'], crop_codes: ['tomato', 'onion'], expertise_crop_codes: [], version: 3,
}
const crops = [
  { code: 'tomato', name: 'Tomato', in_disease_scope: true, in_market_scope: true },
  { code: 'onion', name: 'Onion', in_disease_scope: false, in_market_scope: true },
  { code: 'potato', name: 'Potato', in_disease_scope: true, in_market_scope: true },
]
const latest = (crop: string) => ({
  unit: 'Rs/quintal', attribution: 'Source: AGMARKNET',
  items: [
    { series_id: `s-${crop}-mys`, market: { code: 'MYS', name: 'Mysuru APMC' }, crop_code: crop, trade_date: '2026-12-20', modal: crop === 'tomato' ? 1840 : 2410, min: 1500, max: 2100, arrivals_t: 120, change_day_pct: 3.2, change_week_pct: -4.1, stale: false, last_date: '2026-12-20', distance_km: 4.2 },
    { series_id: `s-${crop}-mnd`, market: { code: 'MND', name: 'Mandya APMC' }, crop_code: crop, trade_date: '2026-12-20', modal: crop === 'tomato' ? 1710 : 2300, min: 1400, max: 1900, arrivals_t: 80, change_day_pct: -1.0, change_week_pct: 2.0, stale: false, last_date: '2026-12-20', distance_km: 41.7 },
  ],
})
const history = {
  series_id: 's-tomato-mys', granularity: 'weekly', unit: 'Rs/quintal', attribution: 'Source: AGMARKNET',
  points: Array.from({ length: 30 }, (_, i) => ({ period: new Date(now.getTime() - (30 - i) * 7 * 86400_000).toISOString().slice(0, 10), modal: Math.round(1600 + 300 * Math.sin(i / 4)), arrivals_t: 100, trading_days: 6 })),
}
const forecast = {
  series_id: 's-tomato-mys', granularity: 'weekly', model: 'sarima', model_version: '1.0.0', trained_at: iso(3), mase: 0.74, baseline: false, outdated: false, unit: 'Rs/quintal', explanation: '',
  horizon: Array.from({ length: 4 }, (_, i) => ({ step: i + 1, period: new Date(now.getTime() + (i + 1) * 7 * 86400_000).toISOString().slice(0, 10), mean: 1850 + i * 20, lo80: 1700, hi80: 2000 + i * 30, lo95: 1600, hi95: 2150 + i * 40 })),
}
const posts = [
  { post_id: 'p1', author_id: 'u-other', title: 'Yellow spots on tomato leaves after rain', body: 'Started three days ago on the lower leaves. What should I spray?', language: 'en', crop_codes: ['tomato'], district_code: 'KA-MY', image_media_ids: [], status: 'visible', score: 4, comment_count: 1, verified_count: 1, edited: false, created_at: iso(1), my_vote: 0 },
]
const comment = { comment_id: 'c1', post_id: 'p1', parent_id: null, author_id: 'u-expert', body: 'Looks like early blight. Remove the lower leaves and spray mancozeb.', status: 'visible', score: 3, verified: true, verified_by: 'u-expert', created_at: iso(0.5), my_vote: 0, replies: [] }
const dealers = [
  { dealer_id: 'd1', user_id: 'u-dealer', shop_name: 'Sri Ganesh Agro Centre', address: 'Bannimantap, Mysuru', district_code: 'KA-MY', location: { lat: 12.33, lon: 76.65 }, categories: ['seed', 'fertiliser'], opening_hours: { mon: [['09:00', '20:00']], tue: [['09:00', '20:00']], wed: [['09:00', '20:00']], thu: [['09:00', '20:00']], fri: [['09:00', '20:00']], sat: [['09:00', '14:00']], sun: [] }, open_now: true, photo_media_ids: [], verified: true, verification: 'current', rating: { bayes: 4.2, count: 12, mean: 4.4 }, distance_km: 3.1 },
]
const conversations = [
  { conversation_id: 'cv1', kind: 'direct', title: null, other_user_id: 'u-expert', last_message_at: iso(0.1), last_seq: 2, unread: 1, last_message: { type: 'text', text: 'Send me a photo of the leaf', sender_id: 'u-expert', deleted: false } },
]
const messages = [
  { message_id: 'm1', conversation_id: 'cv1', seq: 1, sender_id: ME, client_message_id: 'x1', message_type: 'text', content: { text: 'My tomato leaves have spots' }, sent_at: iso(0.2) },
  { message_id: 'm2', conversation_id: 'cv1', seq: 2, sender_id: 'u-expert', client_message_id: 'x2', message_type: 'text', content: { text: 'Send me a photo of the leaf' }, sent_at: iso(0.1) },
]
const notifications = [
  { notification_id: 'n1', type: 'price_alert', title: 'Tomato is above ₹1,800', body: 'Mysuru APMC: ₹1,840 per quintal today.', link: '/prices/tomato/MYS', count: 1, read: false, created_at: iso(0.3) },
  { notification_id: 'n2', type: 'reply', title: 'New answer on your post', body: 'An expert replied to “Yellow spots on tomato leaves”.', link: '/community/p1', count: 2, read: true, created_at: iso(2) },
]
const people: Record<string, object> = {
  'u-other': { user_id: 'u-other', display_name: 'Lakshmi', district_name: 'Mandya', crop_codes: ['tomato'], expertise_crop_codes: [] },
  'u-expert': { user_id: 'u-expert', display_name: 'Dr. Anand', district_name: 'Mysuru', crop_codes: [], expertise_crop_codes: ['tomato'] },
}
const SSE = [
  ['meta', { turn_id: 't1', needs_confirmation: false }],
  ['token', { text: 'Water tomatoes early in the morning at the base of the plant ' }],
  ['token', { text: 'so the leaves stay dry [1].' }],
  ['citation', { index: 1, document_id: 'doc1', title: 'Tomato cultivation practices', publisher: 'ICAR-IIHR', section: 'Irrigation' }],
  ['done', { outcome: 'answered', turn_id: 't1' }],
].map(([e, d]) => `event: ${e}\ndata: ${JSON.stringify(d)}\n\n`).join('')

const token = (roles = ['farmer']) => ({ access_token: 'e2e-token', expires_in: 900, user_id: ME, roles })
const page0 = { items: [], next_cursor: null }

export interface MockOptions { signedIn?: boolean; roles?: string[]; language?: string }

export async function mockApi(page: Page, opts: MockOptions = {}) {
  const state = { signedIn: opts.signedIn ?? true, posted: [] as { url: string; body: unknown }[] }
  const lang = opts.language ?? 'en'
  await page.addInitScript((l) => localStorage.setItem('agn.lang', l), lang)
  // Map tiles come from OpenStreetMap: never hit the network in tests.
  await page.route(/tile\.openstreetmap\.org/, (r) => r.fulfill({ status: 204 }))
  const sent: typeof messages = []
  await page.routeWebSocket(/\/ws/, (ws) => {
    ws.onMessage((m) => {
      const f = JSON.parse(String(m))
      if (f.type !== 'send') return
      const seq = messages.length + sent.length + 1
      sent.push({ message_id: `m${seq}`, conversation_id: f.conversation_id, seq, sender_id: ME, client_message_id: f.client_message_id, message_type: f.message_type, content: { text: f.text }, sent_at: now.toISOString() })
      // the server answers with the ack, and history reads return the message from then on
      setTimeout(() => ws.send(JSON.stringify({ type: 'ack', client_message_id: f.client_message_id, message_id: `m${seq}`, seq, sent_at: now.toISOString() })), 50)
    })
  })
  await page.route('**/api/v1/**', async (route: Route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname.replace('/api/v1/', '')
    const method = req.method()
    const ok = (body: unknown, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) })
    if (method !== 'GET') state.posted.push({ url: path, body: req.postDataJSON?.() ?? null })

    if (path === 'auth/refresh') return state.signedIn ? ok(token(opts.roles)) : ok({ error: { code: 'IDN_REFRESH_INVALID', message: 'Sign in again' } }, 401)
    if (path === 'auth/login') {
      const b = req.postDataJSON()
      if (b.password !== 'correct-horse-battery') return ok({ error: { code: 'IDN_INVALID_CREDENTIALS', message: 'Wrong mobile number or password.' } }, 401)
      state.signedIn = true
      return ok(token(opts.roles))
    }
    if (path === 'auth/logout') { state.signedIn = false; return route.fulfill({ status: 204 }) }
    if (path === 'profiles/me') return ok(method === 'PATCH' ? { ...profile, ...req.postDataJSON(), version: 4 } : { ...profile, language: lang })
    if (path.startsWith('profiles/')) return ok(people[path.split('/')[1]] ?? { user_id: 'x', display_name: 'Farmer', district_name: null, crop_codes: [], expertise_crop_codes: [] })
    if (path === 'catalogue/crops') return ok({ items: crops })
    if (path === 'catalogue/districts') return ok({ items: [{ code: 'KA-MY', state_code: 'KA', name: 'Mysuru', lat: 12.3, lon: 76.6 }, { code: 'KA-MD', state_code: 'KA', name: 'Mandya', lat: 12.5, lon: 76.9 }] })
    if (path === 'notifications/unread-count') return ok({ unread_count: 1 })
    if (path === 'notifications') return ok({ items: notifications, next_cursor: null })
    if (path === 'notification-preferences') return ok({ items: ['price_alert', 'reply', 'verification', 'diagnosis', 'message', 'moderation', 'security'].map((t) => ({ type: t, enabled: true, can_disable: !['moderation', 'security'].includes(t) })) })
    if (path === 'commodities') return ok({ items: crops.map((c, i) => ({ commodity_id: i, crop_code: c.code, agmarknet_name: c.name, unit: 'Rs/quintal' })) })
    if (path === 'prices/latest' || path === 'prices/compare') return ok({ ...latest(url.searchParams.get('commodity') ?? 'tomato'), crop_code: url.searchParams.get('commodity') })
    if (path === 'prices/history') return ok(history)
    if (path === 'forecasts') return ok(forecast)
    if (path === 'alerts') return method === 'POST' ? ok({ alert_id: 'a1' }, 201) : ok({ items: [] })
    if (path === 'assistant/sessions') return method === 'POST' ? ok({ session_id: 'as1' }, 201) : ok({ items: [] })
    if (path === 'assistant/sessions/as1/ask') return route.fulfill({ status: 200, contentType: 'text/event-stream', body: SSE })
    if (path.endsWith('/rating')) return route.fulfill({ status: 204 })
    if (path === 'diagnoses') return ok(page0)
    if (path === 'posts' || path === 'posts/search') return ok({ items: posts, next_cursor: null })
    if (path === 'posts/p1') return ok({ ...posts[0], comments: [comment] })
    if (path === 'dealers/search') return ok({ origin: { lat: 12.3, lon: 76.64, source: 'profile' }, radius_km: 25, items: dealers })
    if (path === 'dealers/d1') return ok(dealers[0])
    if (path === 'dealers/d1/reviews') return method === 'POST' ? ok({ review_id: 'r9' }, 201) : ok({ items: [{ review_id: 'r1', dealer_id: 'd1', farmer_id: 'u-other', rating: 5, text: 'Genuine seeds and fair prices.', created_at: iso(10), reply: null }], next_cursor: null })
    if (path === 'conversations') return ok({ items: conversations })
    if (path === 'conversations/cv1/messages') return method === 'POST' ? ok({ message_id: 'm-new', seq: 3 }, 201) : ok({ items: [...messages, ...sent], next_before_seq: null, last_read_seq: 1 })
    if (path === 'conversations/cv1/read') return route.fulfill({ status: 204 })
    if (path.startsWith('notifications/') && path.endsWith('/read')) return route.fulfill({ status: 204 })
    if (path === 'verifications/me') return ok({ items: [] })
    return ok(page0)
  })
  return state
}

/** WCAG 2.1 AA scan of what is on screen (map tiles are third-party imagery and excluded). */
export async function expectAccessible(page: Page) {
  // Scan the settled screen: a colour caught halfway through a transition or a fade-in is not what readers see.
  await expect(page.locator('[data-animating]')).toHaveCount(0, { timeout: 5000 })
  await page.evaluate(() => Promise.all(document.getAnimations().map((a) => a.finished.catch(() => undefined))))
  const r = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).exclude('.leaflet-tile-pane').analyze()
  expect(r.violations.map((v) => `${v.id}: ${v.nodes.slice(0, 3).map((n) => `${n.target.join(' ')} (${n.failureSummary?.split('\n').slice(1).join(' ').trim()})`).join(', ')}`)).toEqual([])
}

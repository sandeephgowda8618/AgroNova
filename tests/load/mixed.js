// NFR-PLT-SCAL-001: mixed workload, 100 virtual users, 10 minutes, error rate < 1% (AGN-DOC-22 §8).
// NFR-PLT-SCAL-002 is the same run with two replicas of every business service
// (docker compose … up --scale <service>=2); the per-request targets must still hold.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { BASE, auth, uuid } from './lib.js';

export const options = {
  scenarios: { mixed: { executor: 'constant-vus', vus: 100, duration: __ENV.HOLD || '10m' } },
  thresholds: { http_req_failed: ['rate<0.01'], 'http_req_duration{kind:ordinary}': ['p(95)<200'] },
};
const CENTRES = JSON.parse(open('./fixtures/centres.json'));
const ACTIONS = [
  [30, (a) => http.get(`${BASE}/posts?sort=new&limit=20`, { ...a, tags: { name: 'feed', kind: 'ordinary' } })],
  [25, (a) => http.get(`${BASE}/prices/latest?commodity=onion&lat=15.36&lon=75.12`, { ...a, tags: { name: 'prices', kind: 'ordinary' } })],
  [15, (a) => {
    const c = CENTRES[Math.floor(Math.random() * CENTRES.length)];
    return http.get(`${BASE}/dealers/search?lat=${c.lat}&lon=${c.lon}&radius_km=25`, { ...a, tags: { name: 'dealers', kind: 'ordinary' } });
  }],
  [10, (a) => http.get(`${BASE}/profiles/me`, { ...a, tags: { name: 'profile', kind: 'ordinary' } })],
  [10, (a) => http.get(`${BASE}/notifications?limit=20`, { ...a, tags: { name: 'notifications', kind: 'ordinary' } })],
  [5, (a) => http.get(`${BASE}/posts/search?q=blight`, { ...a, tags: { name: 'search', kind: 'ordinary' } })],
  [5, (a) => http.post(`${BASE}/posts`, JSON.stringify({ title: `Field note ${uuid().slice(0, 8)}`,
    body: 'Leaves curling after two days of rain. Anyone else seeing this?', crop_codes: ["tomato"], language: 'en' }),
  { ...a, tags: { name: 'post', kind: 'write' } })],
];
const TOTAL = ACTIONS.reduce((s, [w]) => s + w, 0);

export default function () {
  let pick = Math.random() * TOTAL;
  const [, act] = ACTIONS.find(([w]) => (pick -= w) < 0);
  const r = act(auth());
  // 429 from the daily post limit (BR-COM-001) is the rule working, not a failure
  check(r, { 'ok or rate-limited by rule': (x) => x.status < 400 || x.status === 429 });
  sleep(1);
}

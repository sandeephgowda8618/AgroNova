// NFR-PLT-PERF-001: ordinary reads and writes at 100 virtual users, p95 < 200 ms (AGN-DOC-22 §8).
// Assistant, diagnosis and voice requests have their own targets and scripts.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { BASE, auth, steady, user, uuid } from './lib.js';

export const options = {
  scenarios: { steady: steady(100) },
  thresholds: { 'http_req_duration{scenario:steady,kind:ordinary}': ['p(95)<200'], http_req_failed: ['rate<0.005'] },
};
const T = (name) => ({ tags: { name, kind: 'ordinary' } });

export default function () {
  const a = auth();
  const reads = [
    http.get(`${BASE}/profiles/me`, { ...a, ...T('profile') }),
    http.get(`${BASE}/prices/latest?commodity=tomato&lat=12.97&lon=77.59`, { ...a, ...T('prices_latest') }),
    http.get(`${BASE}/notifications/unread-count`, { ...a, ...T('unread') }),
    http.get(`${BASE}/conversations?limit=20`, { ...a, ...T('conversations') }),
    http.get(`${BASE}/diagnoses?limit=10`, { ...a, ...T('diagnosis_history') }),
  ];
  reads.forEach((r) => check(r, { 'read 2xx': (x) => x.status >= 200 && x.status < 300 }));
  // one write in four iterations: a message to this VU's partner (well under 30 per minute, BR-MSG-004)
  if (Math.random() < 0.25) {
    const conv = conversation(a);
    if (conv) {
      const w = http.post(`${BASE}/conversations/${conv}/messages`, JSON.stringify({ client_message_id: uuid(),
        message_type: 'text', text: 'Rain expected tomorrow, delay spraying.' }), { ...a, ...T('send') });
      check(w, { 'write 201': (x) => x.status === 201 });
    }
  }
  sleep(1);
}

let conv = null;
function conversation(a) {
  if (!conv) {
    const r = http.post(`${BASE}/conversations`, JSON.stringify({ user_id: user(1).user_id }), { ...a, ...T('open') });
    conv = r.status < 300 ? r.json('conversation_id') : null;
  }
  return conv;
}

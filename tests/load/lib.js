// Shared helpers for the TS-07 load tests (AGN-DOC-22 §8). Traffic goes through the gateway (BASE_URL); logins go
// straight to identity-service (IDENTITY_URL, published on 127.0.0.1 only by docker-compose.loadtest.yml) because
// the gateway allows 30 unauthenticated requests per minute per IP (BR-PLT-001), far fewer than the VUs need.
// Accounts come from tests/load/fixtures/users.json, written by tools/seed_loadtest.py.
import http from 'k6/http';
import exec from 'k6/execution';

export const BASE = (__ENV.BASE_URL || 'http://localhost:8000') + '/api/v1';
export const IDENTITY = (__ENV.IDENTITY_URL || 'http://127.0.0.1:8102') + '/api/v1';
export const PROMETHEUS = __ENV.PROMETHEUS_URL || 'http://localhost:9090';
const USERS = JSON.parse(open('./fixtures/users.json')).users;

// Ramp, hold, ramp down: the AGN-DOC-22 §8 run shape. HOLD shortens a smoke run, e.g. HOLD=30s.
export function steady(vus, hold = __ENV.HOLD || '10m') {
  const ramp = __ENV.HOLD ? '10s' : '2m';
  return { executor: 'ramping-vus', stages: [{ duration: ramp, target: vus }, { duration: hold, target: vus },
    { duration: ramp === '10s' ? '5s' : '1m', target: 0 }], gracefulRampDown: '30s' };
}

// Each VU is one farmer. Access tokens last 15 minutes, so a VU logs in again after 12.
const state = { token: null, at: 0, user: null };

export function user(offset = 0) {
  return USERS[(exec.vu.idInTest - 1 + offset) % USERS.length];
}

export function token() {
  if (!state.token || Date.now() - state.at > 12 * 60 * 1000) {
    state.user = user();
    const res = http.post(`${IDENTITY}/auth/login`, JSON.stringify({ identifier: state.user.identifier,
      password: state.user.password, device_label: 'k6' }), { headers: { 'Content-Type': 'application/json' },
      tags: { name: 'login' } });
    if (res.status !== 200) throw new Error(`login failed for ${state.user.identifier}: ${res.status}`);
    state.token = res.json('access_token');
    state.at = Date.now();
  }
  return state.token;
}

export function auth(extra = {}) {
  return { headers: { Authorization: `Bearer ${token()}`, 'Content-Type': 'application/json', ...extra } };
}

export function uuid() {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

// API-15-001…003: start, PUT the bytes to the signed URL, complete. Returns the media id.
export function upload(bytes, contentType, purpose) {
  const start = http.post(`${BASE}/media/uploads`, JSON.stringify({ purpose, content_type: contentType,
    size: bytes.byteLength }), { ...auth(), tags: { name: 'upload_start' } });
  if (start.status !== 201 && start.status !== 200) throw new Error(`upload start ${start.status}`);
  const s = start.json();
  const put = http.request(s.method || 'PUT', s.upload_url, bytes, { headers: s.headers || {},
    tags: { name: 'upload_put' } });
  if (put.status >= 300) throw new Error(`upload put ${put.status}`);
  const done = http.post(`${BASE}/media/uploads/${s.upload_id}/complete`, null, { ...auth(),
    tags: { name: 'upload_complete' } });
  if (done.status >= 300) throw new Error(`upload complete ${done.status}`);
  return done.json('media_id');
}

// The p95 of a server-side histogram over the test window, for targets k6 cannot observe from outside, such as the
// assistant's first streamed token inside one SSE response. Returns seconds, or NaN when Prometheus has no data.
export function serverP95(metric, seconds) {
  const q = `histogram_quantile(0.95, sum by (le) (increase(${metric}_bucket[${Math.max(60, Math.ceil(seconds))}s])))`;
  const res = http.get(`${PROMETHEUS}/api/v1/query?query=${encodeURIComponent(q)}`, { tags: { name: 'prometheus' } });
  const r = res.status === 200 ? res.json('data.result') : [];
  return r && r.length ? parseFloat(r[0].value[1]) : NaN;
}

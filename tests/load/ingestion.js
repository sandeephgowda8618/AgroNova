// NFR-MKT-PERF-001: daily ingestion of all series in < 10 minutes (AGN-DOC-22 §8). Ingestion runs on its schedule
// (FR-MKT-001), so this script reads the recorded runs (API-09-011) and checks the daily ones. ADMIN_IDENTIFIER and
// ADMIN_PASSWORD name an administrator account.
import http from 'k6/http';
import { check } from 'k6';
import { Trend } from 'k6/metrics';
import { BASE, IDENTITY } from './lib.js';

const duration = new Trend('daily_ingestion_s');
export const options = { iterations: 1, thresholds: { daily_ingestion_s: ['max<600'], checks: ['rate==1'] } };

export default function () {
  const login = http.post(`${IDENTITY}/auth/login`, JSON.stringify({ identifier: __ENV.ADMIN_IDENTIFIER,
    password: __ENV.ADMIN_PASSWORD }), { headers: { 'Content-Type': 'application/json' } });
  const headers = { Authorization: `Bearer ${login.json('access_token')}` };
  const runs = http.get(`${BASE}/admin/ingestion/runs?limit=50`, { headers }).json('items')
    .filter((r) => r.kind === 'daily' && r.status === 'succeeded' && r.finished_at);
  check(runs, { 'at least one completed daily run': (r) => r.length > 0 });
  runs.forEach((r) => duration.add((Date.parse(r.finished_at) - Date.parse(r.started_at)) / 1000));
}

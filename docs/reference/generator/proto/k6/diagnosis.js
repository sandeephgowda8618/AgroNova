// NFR-DIS-PERF-001: p(95)<1500 under 5 virtual users (AGN-DOC-22 §7)
import http from 'k6/http';
import { check, sleep } from 'k6';
export const options = {
  scenarios: { steady: { executor: 'ramping-vus', stages: [{ duration: '2m', target: 5 }, { duration: '10m', target: 5 }, { duration: '1m', target: 0 }] } },
  thresholds: { 'http_req_duration{scenario:steady}': ['p(95)<1500'], http_req_failed: ['rate<0.005'] },
};
const BASE = __ENV.BASE_URL || 'https://localhost:8443';
const TOKEN = __ENV.ACCESS_TOKEN;
export default function () {
  const params = { headers: { Authorization: `Bearer ${TOKEN}`, 'Content-Type': 'application/json' } };
  const res = http.post(`${BASE}/api/v1/diagnoses`, JSON.stringify({ seed: __VU }), params);
  check(res, { 'status is 2xx': (r) => r.status >= 200 && r.status < 300 });
  sleep(1);
}

// NFR-PLT-PERF-002: cached feeds and latest prices, p95 < 50 ms (AGN-DOC-22 §8). The VU count is not fixed by the
// target; 150, as in the reference script, keeps the cache hot under load.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { BASE, auth, steady } from './lib.js';

export const options = {
  scenarios: { steady: steady(150) },
  thresholds: { 'http_req_duration{scenario:steady,kind:cached}': ['p(95)<50'], http_req_failed: ['rate<0.005'] },
};

export default function () {
  const a = auth();
  const feed = http.get(`${BASE}/posts?sort=new&limit=20`, { ...a, tags: { name: 'feed', kind: 'cached' } });
  const prices = http.get(`${BASE}/prices/latest?commodity=tomato&lat=12.97&lon=77.59`,
    { ...a, tags: { name: 'prices_latest', kind: 'cached' } });
  check(feed, { 'feed 200': (r) => r.status === 200 });
  check(prices, { 'prices 200': (r) => r.status === 200 });
  sleep(1);
}

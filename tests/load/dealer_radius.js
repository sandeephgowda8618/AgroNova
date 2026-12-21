// NFR-DLR-PERF-001: radius search over 10,000 dealers, p95 < 100 ms (AGN-DOC-22 §8); 50 VUs as in the reference.
// tools/seed_loadtest.py places the dealers around the district centroids.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { BASE, auth, steady } from './lib.js';

export const options = {
  scenarios: { steady: steady(50) },
  thresholds: { 'http_req_duration{scenario:steady,name:dealer_search}': ['p(95)<100'], http_req_failed: ['rate<0.005'] },
};
const CENTRES = JSON.parse(open('./fixtures/centres.json'));
const CATEGORIES = ['', 'seed', 'fertiliser', 'pesticide', 'equipment'];

export default function () {
  const c = CENTRES[Math.floor(Math.random() * CENTRES.length)];
  const cat = CATEGORIES[Math.floor(Math.random() * CATEGORIES.length)];
  const r = http.get(`${BASE}/dealers/search?lat=${c.lat}&lon=${c.lon}&radius_km=25${cat ? `&category=${cat}` : ''}`,
    { ...auth(), tags: { name: 'dealer_search' } });
  check(r, { '200 with dealers': (x) => x.status === 200 && x.json('items').length > 0 });
  sleep(1);
}

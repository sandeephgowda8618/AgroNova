// NFR-DIS-PERF-001: diagnoses at 5 concurrent users, p95 < 1.5 s (AGN-DOC-22 §8). The upload is not part of the
// target; only the diagnosis request (API-08-001) is measured.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { BASE, auth, steady, upload } from './lib.js';

export const options = {
  scenarios: { steady: steady(5) },
  thresholds: { 'http_req_duration{scenario:steady,name:diagnose}': ['p(95)<1500'], http_req_failed: ['rate<0.005'] },
};
const LEAVES = JSON.parse(open('./fixtures/leaves.json')).map((f) => open(`./fixtures/${f}`, 'b'));

export default function () {
  const media = upload(LEAVES[Math.floor(Math.random() * LEAVES.length)], 'image/jpeg', 'diagnosis_image');
  const r = http.post(`${BASE}/diagnoses`, JSON.stringify({ media_id: media }), { ...auth(), tags: { name: 'diagnose' } });
  check(r, { 'diagnosed (201) or queued (202)': (x) => x.status === 201 || x.status === 202 });
  sleep(1);
}

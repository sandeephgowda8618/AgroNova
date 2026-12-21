// NFR-AST-PERF-001/002: assistant questions at 3 concurrent users; first token p95 < 3 s, full answer p95 < 15 s
// (AGN-DOC-22 §8). k6 reads an SSE response only when it is complete, so the full answer is measured here, and the
// first token is read from the assistant's own histogram (assistant_first_token_seconds) over the test window.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Gauge } from 'k6/metrics';
import { BASE, auth, serverP95, steady } from './lib.js';

const firstToken = new Gauge('assistant_first_token_p95_ms');
export const options = {
  scenarios: { steady: steady(3) },
  thresholds: {
    'http_req_duration{scenario:steady,name:ask}': ['p(95)<15000'],
    assistant_first_token_p95_ms: ['value<3000'],
    http_req_failed: ['rate<0.005'],
  },
};
const QUESTIONS = [
  'How do I control late blight in tomato?', 'When should I sow ragi in Karnataka?',
  'What fertiliser dose for maize at knee height?', 'How to manage fall armyworm in maize?',
  'ಟೊಮ್ಯಾಟೊ ಎಲೆ ಸುರುಳಿ ರೋಗಕ್ಕೆ ಏನು ಮಾಡಬೇಕು?', 'टमाटर में अगेती झुलसा का उपचार क्या है?',
];
let session = null;

export function setup() {
  return { started: Date.now() };
}

export default function () {
  const a = auth({ Accept: 'text/event-stream' });
  if (!session) session = http.post(`${BASE}/assistant/sessions`, '{}', { ...a, tags: { name: 'session' } }).json('session_id');
  const r = http.post(`${BASE}/assistant/sessions/${session}/ask`,
    JSON.stringify({ text: QUESTIONS[Math.floor(Math.random() * QUESTIONS.length)] }),
    { ...a, tags: { name: 'ask' }, timeout: '60s' });
  check(r, { 'stream ends with done': (x) => x.status === 200 && x.body.includes('event: done') });
  sleep(2);
}

export function teardown(data) {
  firstToken.add(serverP95('assistant_first_token_seconds', (Date.now() - data.started) / 1000) * 1000);
}

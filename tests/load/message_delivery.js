// NFR-MSG-PERF-001: send to an online recipient, p95 < 1 s measured sender to recipient socket (AGN-DOC-22 §8).
// VUs come in pairs: odd VUs hold a socket and listen, even VUs send to the VU before them. All VUs run in this k6
// process, so the send time written into the message and the receive time share one clock.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { WebSocket } from 'k6/websockets';
import exec from 'k6/execution';
import { Counter, Trend } from 'k6/metrics';
import { BASE, auth, token, user, uuid } from './lib.js';

const delivery = new Trend('message_delivery_ms', true);
const delivered = new Counter('messages_delivered');
const PAIRS = parseInt(__ENV.PAIRS || '25', 10);
export const options = {
  scenarios: { pairs: { executor: 'constant-vus', vus: 2 * PAIRS, duration: __ENV.HOLD || '10m' } },
  // messages_delivered > 0: an empty latency metric would otherwise pass its threshold without measuring anything
  thresholds: { message_delivery_ms: ['p(95)<1000'], messages_delivered: ['count>0'], http_req_failed: ['rate<0.005'] },
};
const WS_BASE = (__ENV.BASE_URL || 'http://localhost:8000').replace(/^http/, 'ws');
let conv = null;

export default function () {
  if (exec.vu.idInTest % 2 === 1) listen();
  else send();
}

function listen() {
  // one socket per iteration; it stays open until the scenario ends, and a closed socket starts a new iteration
  const ws = new WebSocket(`${WS_BASE}/ws?token=${encodeURIComponent(token())}`);
  ws.onopen = () => ws.send(JSON.stringify({ type: 'hello', cursors: {} }));
  ws.onmessage = (e) => {
    const f = JSON.parse(e.data);
    if (f.type === 'ping') ws.send('{"type":"pong"}');
    const text = f.type === 'message' && f.content ? f.content.text : null;
    if (typeof text === 'string' && text.startsWith('k6:')) {
      delivery.add(Date.now() - parseInt(text.slice(3), 10));
      delivered.add(1);
    }
  };
}

function send() {
  const a = auth();
  if (!conv) {
    const r = http.post(`${BASE}/conversations`, JSON.stringify({ user_id: user(-1).user_id }), { ...a, tags: { name: 'open' } });
    check(r, { 'conversation open': (x) => x.status === 200 || x.status === 201 });
    conv = r.json('conversation_id');
    sleep(2); // let the listener connect before the first message
  }
  const r = http.post(`${BASE}/conversations/${conv}/messages`, JSON.stringify({ client_message_id: uuid(),
    message_type: 'text', text: `k6:${Date.now()}` }), { ...a, tags: { name: 'send' } });
  check(r, { sent: (x) => x.status === 201 });
  sleep(3); // 20 a minute, inside BR-MSG-004's 30
}

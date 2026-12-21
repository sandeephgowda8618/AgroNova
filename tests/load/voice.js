// NFR-VOX-PERF-001: transcription of 30 s of audio, p95 < 10 s (AGN-DOC-22 §8). The assistant transcribes a voice
// question before it starts the answer stream (AssistantService.prepare), so the time to the first response byte of
// the ask request is the transcription time plus a small, constant overhead. 3 VUs, the assistant's concurrency.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Trend } from 'k6/metrics';
import { BASE, auth, steady, upload } from './lib.js';

const transcription = new Trend('voice_transcription_ms', true);
export const options = {
  scenarios: { steady: steady(3) },
  thresholds: { voice_transcription_ms: ['p(95)<10000'], http_req_failed: ['rate<0.005'] },
};
const AUDIO = open('./fixtures/question-30s.wav', 'b');
let session = null;

export default function () {
  const a = auth({ Accept: 'text/event-stream' });
  if (!session) session = http.post(`${BASE}/assistant/sessions`, '{}', { ...a, tags: { name: 'session' } }).json('session_id');
  const media = upload(AUDIO, 'audio/wav', 'assistant_audio');
  const r = http.post(`${BASE}/assistant/sessions/${session}/ask`, JSON.stringify({ media_id: media, language: 'hi' }),
    { ...a, tags: { name: 'voice_ask' }, timeout: '60s' });
  check(r, { 'transcribed (meta event)': (x) => x.status === 200 && x.body.includes('event: meta') });
  transcription.add(r.timings.waiting);
  sleep(2);
}

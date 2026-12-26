// Latency benchmark for the Ask page (RC-050). One farmer at a time asks a fixed set of questions, so each run
// measures the same work and runs can be compared: tools/perf_report.py turns the stored results into perf/README.md
// table. Unlike the TS-07 load scripts (fixed load, pass/fail against AGN-DOC-22 §8), this one records numbers.
//
//   k6 run -e LABEL=baseline tests/load/bench.js        # writes perf/results/<UTC date>_<LABEL>.json
//   python tools/perf_report.py                          # rebuilds the perf/README.md table from every stored run
//
// k6 reads a streamed (SSE) answer only when it is complete, so the times inside one answer (first words on screen,
// search, generation) come from the `timings` the assistant puts in its done event; k6 measures the whole request.
// Spoken answers: the first part's audio is asked for until it is ready, as the Listen button does.
// Accounts: three bench-only farmers seeded by tools/seed_dev.py; 30 questions an hour each (rate limit), a run
// asks at most 9 of each.
import http from 'k6/http';
import { check, sleep } from 'k6';
import { Counter, Trend } from 'k6/metrics';

const BASE = (__ENV.BASE_URL || 'http://localhost:8000') + '/api/v1';
const PASSWORD = __ENV.FARMER_PASSWORD || 'Krishi-e2e-test-2026';
const FARMERS = { en: '+919800000011', kn: '+919800000012', hi: '+919800000013' };  // bench-only accounts
const LABEL = (__ENV.LABEL || 'run').replace(/[^A-Za-z0-9._-]/g, '-');
const AUDIO = __ENV.AUDIO !== '0';
const VOICE = { en: open('./fixtures/question-en.wav', 'b'), hi: open('./fixtures/question-hi.wav', 'b') };

// Questions the loaded guides answer (RC-045), and two they do not, which must be refused quickly.
const QUESTIONS = [
  ['en', 'When should I irrigate wheat after sowing?'],
  ['en', 'How much fertilizer should I give for hybrid tomato?'],
  ['en', 'How do I control fall armyworm in maize?'],
  ['en', 'What spacing is recommended for onion?'],
  ['en', 'How do I control blast in rice?'],
  ['en', 'How do I control late blight in potato?'],
  ['en', 'What is the price of gold today?'],
  ['kn', 'ಮೆಕ್ಕೆಜೋಳದಲ್ಲಿ ತುಕ್ಕು ರೋಗವನ್ನು ಹೇಗೆ ನಿಯಂತ್ರಿಸುವುದು?'],
  ['kn', 'ಗೋಧಿಗೆ ಬಿತ್ತನೆಯ ನಂತರ ಯಾವಾಗ ನೀರು ಹಾಯಿಸಬೇಕು?'],
  ['kn', 'ಹೈಬ್ರಿಡ್ ಟೊಮೆಟೊಗೆ ಎಷ್ಟು ರಸಗೊಬ್ಬರ ನೀಡಬೇಕು?'],
  ['hi', 'गेहूं में बुवाई के बाद सिंचाई कब करनी चाहिए?'],
  ['hi', 'मक्का में फॉल आर्मीवर्म को कैसे नियंत्रित करें?'],
];

const T = (name) => new Trend(name, true);
const m = {
  first: T('ask_first_text_ms'), total: T('ask_total_ms'), search: T('ask_search_ms'),
  generate: T('ask_generate_ms'), request: T('ask_request_ms'), audio: T('audio_first_part_ms'),
  stt: T('voice_transcription_ms'), answered: new Counter('ask_answered'), refused: new Counter('ask_refused'),
  failed: new Counter('ask_failed'),
};

export const options = {
  scenarios: { bench: { executor: 'per-vu-iterations', vus: 1, iterations: 1, maxDuration: '45m' } },
  summaryTrendStats: ['min', 'med', 'p(90)', 'p(95)', 'max', 'count'],
};

function login(mobile) {
  const r = http.post(`${BASE}/auth/login`, JSON.stringify({ identifier: mobile, password: PASSWORD }),
    { headers: { 'Content-Type': 'application/json' }, tags: { name: 'login' } });
  if (r.status !== 200) throw new Error(`login ${mobile}: ${r.status} ${r.body}`);
  return { Authorization: `Bearer ${r.json('access_token')}`, 'Content-Type': 'application/json' };
}

// The events of a finished SSE body, in order: [{event, data}]
function events(body) {
  const out = [];
  for (const block of (body || '').split('\n\n')) {
    const ev = /^event: (.*)$/m.exec(block);
    const data = /^data: (.*)$/m.exec(block);
    if (ev && data) {
      try { out.push({ event: ev[1].trim(), data: JSON.parse(data[1]) }); } catch (_) { /* partial block */ }
    }
  }
  return out;
}

function upload(h, bytes) {
  const s = http.post(`${BASE}/media/uploads`, JSON.stringify({ purpose: 'assistant_audio', content_type: 'audio/wav',
    size: bytes.byteLength }), { headers: h, tags: { name: 'upload_start' } }).json();
  http.request(s.method || 'PUT', s.upload_url, bytes, { headers: s.headers || {}, tags: { name: 'upload_put' } });
  return http.post(`${BASE}/media/uploads/${s.upload_id}/complete`, null, { headers: h,
    tags: { name: 'upload_complete' } }).json('media_id');
}

function ask(h, session, body, lang) {
  const tags = { lang, name: 'ask' };
  const r = http.post(`${BASE}/assistant/sessions/${session}/ask`, JSON.stringify(body),
    { headers: { ...h, Accept: 'text/event-stream' }, tags, timeout: '120s' });
  const ev = events(r.body);
  const done = ev.find((e) => e.event === 'done');
  check(r, { 'answer stream finished': () => r.status === 200 && !!done });
  if (!done) { m.failed.add(1, tags); return null; }
  const t = done.data.timings || {};
  m.request.add(r.timings.duration, tags);
  if (t.first_text_ms != null) m.first.add(t.first_text_ms, tags);
  if (t.total_ms != null) m.total.add(t.total_ms, tags);
  if (t.search_ms != null) m.search.add(t.search_ms, tags);
  if (t.generate_ms != null) m.generate.add(t.generate_ms, tags);
  (done.data.outcome === 'answered' ? m.answered : m.refused).add(1, tags);
  return { done: done.data, request: r };
}

// Ask for the first part of the spoken answer until it is ready (503 while it is being made), as the player does.
function firstAudio(h, done, lang) {
  if (!AUDIO || done.outcome !== 'answered') return;
  const t0 = Date.now();
  while (Date.now() - t0 < 120000) {
    const r = http.get(`${BASE}/assistant/turns/${done.turn_id}/audio?part=0`, { headers: h,
      tags: { name: 'audio', lang }, responseCallback: http.expectedStatuses(200, 503) });
    if (r.status === 200) { m.audio.add(Date.now() - t0, { lang }); return; }
    if (r.status !== 503) return;
    sleep(0.5);
  }
}

export default function () {
  const heads = {}; const sessions = {};
  for (const lang of Object.keys(FARMERS)) {
    heads[lang] = login(FARMERS[lang]);
    sessions[lang] = http.post(`${BASE}/assistant/sessions`, '{}', { headers: heads[lang],
      tags: { name: 'session' } }).json('session_id');
  }
  for (const [lang, q] of QUESTIONS) {
    // a new session per question: no follow-up rewriting, so every run does the same work
    const s = http.post(`${BASE}/assistant/sessions`, '{}', { headers: heads[lang], tags: { name: 'session' } })
      .json('session_id');
    const out = ask(heads[lang], s, { text: q, language: lang }, lang);
    if (out) firstAudio(heads[lang], out.done, lang);
  }
  for (const lang of Object.keys(VOICE)) {  // spoken questions: time to the transcript (first response byte)
    const media = upload(heads[lang], VOICE[lang]);
    const out = ask(heads[lang], sessions[lang], { media_id: media, language: lang, confirmed: true }, lang);
    if (out) m.stt.add(out.request.timings.waiting, { lang });
  }
}

// One JSON file per run: what ran (label, commit, settings given in env) and each metric's distribution.
export function handleSummary(data) {
  const pick = (name) => {
    const v = data.metrics[name] && data.metrics[name].values;
    return v ? { med: v.med, p90: v['p(90)'], p95: v['p(95)'], max: v.max, min: v.min, count: v.count } : null;
  };
  const count = (name) => (data.metrics[name] ? data.metrics[name].values.count : 0);
  const now = new Date().toISOString();
  const result = {
    label: LABEL, at: now, commit: __ENV.GIT_COMMIT || null, notes: __ENV.NOTES || null,
    questions: QUESTIONS.length, voice_questions: Object.keys(VOICE).length,
    metrics: Object.fromEntries(['ask_first_text_ms', 'ask_total_ms', 'ask_search_ms', 'ask_generate_ms',
      'ask_request_ms', 'audio_first_part_ms', 'voice_transcription_ms'].map((k) => [k, pick(k)])),
    outcomes: { answered: count('ask_answered'), refused: count('ask_refused'), failed: count('ask_failed') },
  };
  const file = `${__ENV.RESULTS_DIR || 'perf/results'}/${now.slice(0, 10)}_${LABEL}.json`;
  const lines = Object.entries(result.metrics).filter(([, v]) => v)
    .map(([k, v]) => `  ${k.padEnd(24)} med ${Math.round(v.med)} ms   p95 ${Math.round(v.p95)} ms   n=${v.count}`);
  return {
    [file]: JSON.stringify(result, null, 2) + '\n',
    stdout: `\n${LABEL}: ${JSON.stringify(result.outcomes)}\n${lines.join('\n')}\nsaved ${file}\n`,
  };
}

# TS-07 load tests (k6)

One script per AGN-DOC-22 §8 target. Each script's threshold equals the target, so a breach fails the run.

| Script | Target | Load |
|---|---|---|
| `ordinary_requests.js` | NFR-PLT-PERF-001: ordinary reads and writes, p95 < 200 ms | 100 VUs |
| `cached_reads.js` | NFR-PLT-PERF-002: cached feed and latest prices, p95 < 50 ms | 150 VUs |
| `dealer_radius.js` | NFR-DLR-PERF-001: radius search over 10,000 dealers, p95 < 100 ms | 50 VUs |
| `message_delivery.js` | NFR-MSG-PERF-001: sender to recipient socket, p95 < 1 s | 25 pairs |
| `assistant.js` | NFR-AST-PERF-001/002: first token p95 < 3 s, full answer p95 < 15 s | 3 VUs |
| `diagnosis.js` | NFR-DIS-PERF-001: diagnosis p95 < 1.5 s | 5 VUs |
| `voice.js` | NFR-VOX-PERF-001: transcription of 30 s of audio, p95 < 10 s | 3 VUs |
| `mixed.js` | NFR-PLT-SCAL-001: mixed workload, error rate < 1% (SCAL-002: same with `--scale <service>=2`) | 100 VUs, 10 min |
| `ingestion.js` | NFR-MKT-PERF-001: daily ingestion < 10 min, from the recorded runs | 1 iteration |

Each run ramps up for 2 minutes, holds for 10, and ramps down for 1 (`HOLD=30s` gives a short smoke run).

```sh
cd infrastructure/compose
docker compose -f docker-compose.yml -f docker-compose.loadtest.yml --profile all up -d
cd ../.. && python tools/seed_loadtest.py          # accounts, 10,000 dealers, posts, leaf photos, 30 s voice question
k6 run tests/load/ordinary_requests.js              # BASE_URL, IDENTITY_URL, PROMETHEUS_URL default to the local stack
ADMIN_IDENTIFIER=admin@agronova.local ADMIN_PASSWORD=… k6 run tests/load/ingestion.js
```

Two targets are read from the services rather than from k6:
- **Assistant first token.** k6 reads an SSE response only once it is complete, so `assistant.js` takes the first-token p95 for the run window from the assistant's `assistant_first_token_seconds` histogram in Prometheus.
- **Voice transcription.** The assistant transcribes before it opens the answer stream, so `voice.js` measures the time to the first response byte.

Grafana shows the run live. The load-test collector keeps every slow or failed trace (AGN-DOC-19 §8).

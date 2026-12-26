# AgroNova — Farmer Platform 2.0

An agricultural intelligence platform that a farmer can talk to in their own language, which gives grounded advice,
diagnoses crop problems honestly, explains where mandi prices are heading, and connects farmers with experts, dealers
and other farmers. All AI models run locally.
The design is specified by the reference set in [`docs/reference/`](docs/reference)
(AGN-DOC-01 … AGN-DOC-23); the Project Blueprint (AGN-DOC-01) breaks ties.

## Repository layout (AGN-DOC-01 §12)

| Path | Contents |
|---|---|
| `services/` | 15 microservices (SVC-01 … SVC-15), one database each (AP-01) |
| `libs/agn_common` | Shared service toolkit: app factory, error model, auth, outbox, idempotent consumer, idempotency keys |
| `contracts/` | Event JSON Schemas (CloudEvents 1.0), service registry; OpenAPI and proto as services land |
| `infrastructure/` | Docker Compose stack, Postgres (PostGIS + pgvector), Kafka topics, Kong, Prometheus, Grafana |
| `frontend/` | React + TypeScript + Tailwind web client |
| `ml/` | Model download, training and evaluation |
| `docs/` | Reference documents, ADRs |
| `tools/` | Generators that keep code consistent with the reference set |

## Generated from the reference set
Schemas, event contracts, Kafka topics and Kong routes are generated, not hand-written, so they cannot drift from
the documents:

```bash
python tools/export_schema.py     # AGN-DOC-09 DDL  -> services/<svc>/migrations/sql/0001_initial.sql
python tools/export_contracts.py  # AGN-DOC-06 §8 / AGN-DOC-11 §8 -> contracts/events/*.json, infrastructure/kafka/topics.json
python tools/gen_kong.py          # AGN-DOC-06 §5 routes -> infrastructure/kong/kong.yml
tools/gen_proto.sh                # contracts/proto -> libs/agn_common/src/agn_proto (gRPC stubs)
python tools/gen_secrets.py       # development service keys -> secrets/ (git-ignored)
python tools/market_catalogue.py  # provisional market list (RC-005) -> market/profile seed migrations
python tools/export_districts.py  # profile district catalogue -> dealer district_centroids
```
CI fails if the generated files are out of date.

## Run locally
```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp infrastructure/compose/.env.example infrastructure/compose/.env
docker compose -f infrastructure/compose/docker-compose.yml --profile core up -d --build
# Gateway: http://localhost:8000 · Mailpit: http://localhost:8025 · MinIO console: http://localhost:9001
```

## Web client
```bash
cd frontend && npm ci
npm run dev        # http://localhost:5173, proxies /api and /ws to the gateway (AGN_GATEWAY, default :8000)
npm test           # unit tests (vitest); npm run test:coverage enforces 85 % of lines in src/lib
npm run e2e        # Playwright against the production build with a mocked API: 360 px and desktop, axe WCAG 2.1 AA
npm run build      # fails if any UI string is untranslated (NFR-PLT-USE-001)
```
UI strings are written once as `t('key', 'English default')`. `npm run i18n:extract` rebuilds
`src/i18n/locales/en.json`, and `.venv-speech/bin/python tools/translate_ui.py` machine-translates new keys into
hi, kn, te and ta with IndicTrans2. The translations stay marked review pending until a native speaker signs
each language off (RC-020).

## Observability (AGN-DOC-19)

`docker compose --profile observability up` adds Prometheus (:9090), Grafana (:3000, folder *AgroNova*) and cAdvisor.
Alert rules and dashboards are generated from one specification, so edit `tools/gen_observability.py` and not the YAML or JSON it writes:

- the 14 §10 alerts go to `infrastructure/prometheus/alert_rules.yml` and, routed by Grafana, to e-mail in Mailpit (:8025);
- the six §11 dashboards go to `infrastructure/grafana/dashboards/`;
- `promtool test rules infrastructure/prometheus/alert_rules.test.yml` replays the burn-rate findings;
- every alert links to a runbook in [docs/runbooks.md](docs/runbooks.md).

Traces go to Tempo and logs to Loki through the OpenTelemetry collector (`AGN_OTEL_ENDPOINT`); in Grafana, a trace links to its log lines and back.

Health endpoints: `/health/live`, `/health/ready` and `/health/startup`. Metrics: `/metrics`, with §9.2 names.

## Test
```bash
.venv/bin/pytest libs                                   # shared library
(cd services/identity-service && ../../.venv/bin/pytest)  # each service from its own folder
```
Integration tests use a real PostgreSQL with PostGIS and pgvector (`AGN_TEST_PG`, default
`postgresql://localhost:5434/postgres`). Without Docker, `tools/dev-pg.sh start` runs one from Homebrew
(`brew install postgresql@18 postgis pgvector`).

## Measured latency

<!-- perf:start -->
Measured with `tests/load/bench.js` (k6) on one Mac, the whole stack in Docker (20 GB VM, CPU only): 12 typed questions in English, Kannada and Hindi, asked one at a time, and two spoken questions. Times inside an answer are reported by the assistant in its final event; k6 times the requests. Each column is one run, oldest first; ✅/❌ compare the p95 with the design target. Times count the questions that finished: one that timed out (a search over its 4 s deadline) is counted under failed, so read the last row with the others. Raw results: `perf/results/`. Regenerate with `python tools/perf_report.py`.

| Measure (median / p95) | Design target | **baseline**<br>2026-12-26 | **row-passages**<br>2026-12-26 | **read-ahead-2**<br>2026-12-26 | **collector-fixed**<br>2026-12-26 | **settled**<br>2026-12-26 | **reranker-tuned**<br>2026-12-26 | **text-only**<br>2026-12-26 |
|---|---|---|---|---|---|---|---|---|
| First words on screen | NFR-AST-PERF-001: p95 < 3 s | 15.7 s / 22.6 s ❌ | 11.3 s / 18.7 s ❌ | 15.9 s / 20.6 s ❌ | 13.9 s / 18.1 s ❌ | 13.7 s / 37.1 s ❌ | 11.6 s / 36.1 s ❌ | 11.1 s / 30.2 s ❌ |
| Full answer | NFR-AST-PERF-002: p95 < 15 s | 25.3 s / 39.4 s ❌ | 15.4 s / 36.4 s ❌ | 24.6 s / 36.5 s ❌ | 20.1 s / 36.0 s ❌ | 21.0 s / 37.2 s ❌ | 18.9 s / 36.1 s ❌ | 13.8 s / 40.0 s ❌ |
| Knowledge search (inside the answer) | Search deadline 4 s (call table) | 3.4 s / 3.8 s ✅ | 2.0 s / 2.6 s ✅ | 3.6 s / 3.6 s ✅ | 2.6 s / 3.8 s ✅ | 2.5 s / 3.4 s ✅ | 2.0 s / 3.4 s ✅ | 1.6 s / 3.6 s ✅ |
| Writing and checking the answer | – | 23.8 s / 35.8 s | 17.5 s / 35.1 s | 21.0 s / 32.7 s | 19.0 s / 33.6 s | 19.0 s / 35.6 s | 17.4 s / 33.0 s | 12.3 s / 37.8 s |
| First spoken part ready, after the answer | AGN-DOC-15 §8: 6 s to first audio | 71.7 s / 88.1 s ❌ | 38.2 s / 77.6 s ❌ | 71.3 s / 75.5 s ❌ | 0.2 s / 67.7 s ❌ | 0.2 s / 0.3 s ✅ | 35.8 s / 98.9 s ❌ | – |
| Spoken question to transcript (5 s clips) | NFR-VOX-PERF-001: 30 s audio < 10 s | 6.7 s / 7.4 s ✅ | – | – | – | – | – | – |
| Answered / refused / failed | – | 8 / 1 / 5 | 5 / 1 / 8 | 3 / 0 / 11 | 8 / 1 / 5 | 5 / 2 / 7 | 6 / 4 / 4 | 10 / 2 / 2 |

- **baseline** (2026-12-26 06:00 UTC, commit `2eb29fc`): Qwen3.5-4B (RC-049); 350-token passages; 600-token passage budget; 192 answer tokens
- **row-passages** (2026-12-26 06:22 UTC, commit `fb990fd`): 200-token passages, one per table row; any-word keyword search; row-name match; crop sections; 800-token passage budget, 256 answer tokens
- **read-ahead-2** (2026-12-26 08:42 UTC, commit `fe0628b`): as row-passages, plus spoken answers rendered at most 2 parts ahead (was the whole answer)
- **collector-fixed** (2026-12-26 08:51 UTC, commit `f71f2de`): as read-ahead-2, plus the OTel collector capped at 1 CPU and discarding traces while Tempo/Loki are off (it had been using ~11 CPUs)
- **settled** (2026-12-26 08:57 UTC, commit `f71f2de`): same code as collector-fixed, started with the voice runtime idle (the collector-fixed run overlapped the start-up pre-recordings)
- **reranker-tuned** (2026-12-26 09:12 UTC, commit `b62cdd0`): as settled, plus rerank 12 candidates (was 20) at 320 tokens (was 512); rows naming the pest or disease asked about always reach the reranker
- **text-only** (2026-12-26 09:21 UTC, commit `b62cdd0`): same code as reranker-tuned; Listen not pressed (AUDIO=0): the Ask pipeline without spoken answers competing for the CPU
<!-- perf:end -->

## Status
| Phase | Scope | State |
|---|---|---|
| 0 | Monorepo, shared library, contracts, Compose, CI | Done |
| 1 | identity (SVC-02), profile (SVC-03), media (SVC-15), internal gRPC | Done |
| 2 | market-data (SVC-09), community (SVC-11), dealer (SVC-12), messaging (SVC-13), notification (SVC-14) | Done |
| 3 | Local AI services (SVC-04 to SVC-08, SVC-10) | Done |
| 4 | Web client: React, TypeScript, Tailwind, PWA, 5 languages | Done (translations pending native review) |
| 5 | Hardening and release | Planned |

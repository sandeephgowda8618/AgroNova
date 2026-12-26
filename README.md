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

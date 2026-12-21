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

## Test
```bash
.venv/bin/pytest libs                                   # shared library
(cd services/identity-service && ../../.venv/bin/pytest)  # each service from its own folder
```
Integration tests use a real PostgreSQL with PostGIS and pgvector (`AGN_TEST_PG`, default
`postgresql://localhost:5434/postgres`). Without Docker, `tools/dev-pg.sh start` runs one from Homebrew
(`brew install postgresql@18 postgis pgvector`).

## Status
| Phase | Scope | State |
|---|---|---|
| 0 | Monorepo, shared library, contracts, Compose, CI | Done |
| 1 | identity (SVC-02), profile (SVC-03), media (SVC-15), internal gRPC | Done |
| 2 | market-data (SVC-09), community (SVC-11), dealer (SVC-12), messaging (SVC-13) done; notification | In progress |
| 3 | Local AI services | Planned |
| 4 | Frontend | Planned |
| 5 | Hardening and release | Planned |

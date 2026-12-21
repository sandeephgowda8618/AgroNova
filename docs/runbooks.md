# Runbooks RB-01 to RB-10

Every alert in `infrastructure/prometheus/alert_rules.yml` links here (AGN-DOC-19 §10.2). **Page** means act now; **ticket** means act within a working day.
Each runbook gives the symptoms, the checks to run and the actions that are safe to take. Actions that lose data are never listed here; they need a written plan.

Useful places:

| What | Where |
|---|---|
| Dashboards | Grafana http://localhost:3000, folder *AgroNova* |
| Raw metrics and alert state | Prometheus http://localhost:9090/alerts |
| Alert e-mail | Mailpit http://localhost:8025 |
| Service health | `curl -s localhost:<port>/health/ready \| jq` (ports 8102–8115, see `infrastructure/prometheus/prometheus.yml`) |
| Logs | `docker compose -f infrastructure/compose/docker-compose.yml logs -f <service>`. Filter on `request_id` or `trace_id` |

<a id="rb-01"></a>
## RB-01 · Error budget burning (ApiErrorBudgetBurn*)

**Symptoms.** A service returns 5xx on more than its 0.5% budget allows. The 5-minute rule means an acute outage; the 1-day and 3-day tickets mean a slow leak.

**Checks.**
1. On *Service* (pick the service), look at *Errors per route* to see which routes fail and since when.
2. On *Service*, check *Breakers to dependencies* and *Calls refused*. A 503 from an open breaker means the cause is downstream, so follow that dependency.
3. Run `/health/ready` for the service and read which check fails.
4. In the logs, filter `level=error` for the service and group by `error_code`.

**Safe actions.** Restart a service that is not ready (`docker compose restart <service>`). Roll back the last deployment of that service (AGN-DOC-21 §9). Do not raise the error budget to silence the alert.

<a id="rb-02"></a>
## RB-02 · Ordinary requests slow (ApiLatencyHigh)

**Symptoms.** p95 of non-AI requests has been above 200 ms for 10 minutes (NFR-PLT-PERF-001).

**Checks.**
1. On *Service*, find the slow route in *p95 per route*.
2. Look at gRPC p95 by method. A slow dependency shows up there and in the retries.
3. Find the route's queries (their Q-IDs from AGN-DOC-10 are commented in the code) and run `EXPLAIN (ANALYZE, BUFFERS)` on them in that service's database.
4. Check the Redis hit rate. A cold cache after a restart is expected and recovers within minutes.
5. On *Host resources*, check memory pressure.

**Safe actions.** Add the missing index through a migration (AGN-DOC-10). Restart a container whose memory keeps growing. Stop load tests running against the development stack.

<a id="rb-03"></a>
## RB-03 · Circuit breaker open (CircuitBreakerOpen)

**Symptoms.** A service stopped calling one dependency after 5 consecutive failures, or 50% over 20 calls. Users get the documented fallback (AGN-DOC-05 §6.1).

**Checks.**
1. Run `/health/ready` on the dependency named in the alert.
2. Check that dependency's own error and latency panels.
3. For a model-backed dependency (llm, speech, knowledge, disease), check that the model loaded: the `models` checks in readiness, and `curl -s localhost:8081/health` for llama-server (started with `tools/llm-server.sh`).

**Safe actions.** Fix or restart the dependency. The breaker half-opens after 30 s and closes on the first successful trial, so nothing needs resetting by hand.

<a id="rb-04"></a>
## RB-04 · Consumer lag (KafkaConsumerLag)

**Symptoms.** A consumer group is taking records more than 30 s after they were produced (NFR-PLT-OBS-005).

**Checks.**
1. On *Events*, check *Records consumed by outcome* for retries and *Consumer p95 processing time*.
2. Look for `consumer_retry` lines in that service's logs.
3. Run `docker compose exec kafka /opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server localhost:9092 --describe --group <group>`.

**Safe actions.** Restart the consuming service. Processing is idempotent (`processed_events`), so redelivery is safe. Fix a failing dependency first if the retries point at one.

<a id="rb-05"></a>
## RB-05 · Outbox not draining (OutboxStuck)

**Symptoms.** The oldest unpublished outbox row in a service is older than 60 s (AGN-DOC-18 §6.3). Events are not lost, but nothing downstream sees them.

**Checks.**
1. Check that Kafka is up and reachable (`docker compose ps kafka`).
2. Look for `outbox_relay_error` in the service logs.
3. Check who holds the relay lock: `SELECT pid, granted FROM pg_locks WHERE locktype = 'advisory'` in the service database.

**Safe actions.** Restart Kafka or the service. The relay resumes from the oldest PENDING row in sequence order, and consumers deduplicate. Never mark rows PUBLISHED by hand.

<a id="rb-06"></a>
## RB-06 · Dead-letter records (DeadLetterRecords)

**Symptoms.** Records were moved to `<topic>.dlt` after their retries, or straight away for a permanent error.

**Checks.**
1. Read the record headers: `x-error`, `x-original-offset` and `x-consumer-group`. Run `docker compose exec kafka /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server localhost:9092 --topic <topic>.dlt --property print.headers=true --from-beginning`.
2. Validate the payload against `contracts/events/<type>.json`.

**Safe actions.** Fix the consumer or the producer, then replay the dead-lettered records to the original topic with the same `ce_id`. Duplicates are skipped by `processed_events`.

<a id="rb-07"></a>
## RB-07 · Service not ready (ServiceNotReady)

**Symptoms.** `/health/ready` returns 503, or Prometheus cannot scrape the service.

**Checks.**
1. Run `curl -s localhost:<port>/health/ready | jq .checks` to see which required check fails (database, models).
2. Run `docker compose ps` and read the logs for a crash loop.
3. If the database check fails, run `pg_isready -h localhost -p 5434`. Each service has its own database, so only that service should be affected (§12, *Database down*).
4. If a model check fails, confirm `ml/models/<model-id>/current/MANIFEST.json` exists.

**Safe actions.** Start the database or restart the service. Install a missing model with `python tools/download_models.py <model-id>` (add `--gated` for gated models). Redis failures mark a service *degraded* and never page.

<a id="rb-08"></a>
## RB-08 · Model fallback rate high (ModelFallbackRateHigh)

**Symptoms.** More than 20% of a model's requests fail over 15 minutes and users get fallbacks (NFR-PLT-OBS-004).

**Checks.**
1. On *Models*, check *Requests by outcome* for that model.
2. Look for `model_*` and engine errors in the service log.
3. Check memory pressure. Models fail to load when the 24 GB budget is exhausted (AGN-DOC-13).
4. For the LLM, run `curl -s localhost:8081/health` and check `agn_llm_queue_depth`.

**Safe actions.** Restart the model-serving service. Roll back to the previous model version in the registry (AGN-DOC-13 §7); do not promote a new one.

<a id="rb-09"></a>
## RB-09 · Market ingestion missed (MarketIngestionMissed)

**Symptoms.** No ingestion run has succeeded for 26 hours. Prices go stale and are labelled as such (FR-MKT-006).

**Checks.**
1. Run `SELECT kind, status, started_at, error FROM ingestion_runs ORDER BY started_at DESC LIMIT 5` in `agn_market`.
2. Check the data.gov.in API key and quota (`AGN_DATAGOV_API_KEY`).
3. Confirm the leader lock is not held by a dead instance: `redis-cli PTTL agn:market:lock:ingest`. The lock expires by itself within an hour.

**Safe actions.** Request a replay of the missed dates as an administrator (API-09-012, `POST /api/v1/admin/ingestion/replays`). Runs are idempotent upserts with revisions, so a repeated run is safe.

<a id="rb-10"></a>
## RB-10 · Host memory pressure (HostMemoryPressure)

**Symptoms.** Containers use more than 92% of the 24 GB budget (AGN-DOC-13). llama-server runs on the host and is not counted here.

**Checks.**
1. On *Host resources*, check *Memory per container* to find the one that grew.
2. Compare it with its `mem_limit` in the compose file.

**Safe actions.** Stop the profiles not in use (`ai`, `observability`) or the load-test stack. Restart a container whose memory keeps growing, and open a ticket for the leak.

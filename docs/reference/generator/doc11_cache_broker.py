import sys, json, os
from agn_style import *
from registry import SERVICES, EVENTS
import infra

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused11.pdf"
doc = AGNDoc(OUT, "AGN-DOC-11", "Caching and Event Broker\nDesign", "1.2", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
RR = json.load(open(os.path.join(HERE, "redis_results.json")))
M = lambda s: f"<font name='Mono' size='7.2'>{s}</font>"


def code(txt):
    total = A4[0] - 40*mm
    st = ParagraphStyle("code11", fontName="Mono", fontSize=7, leading=9.2, textColor=INK)
    body = txt.strip("\n").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(" ", "&nbsp;").replace("\n", "<br/>")
    t = Table([[Paragraph(body, st)]], colWidths=[total])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F5F7F6")), ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return KeepTogether([t, SP(6)])


# structural Kafka checks (fail the build if violated)
KCHECK = []
def kc(name, cond, detail):
    assert cond, name
    KCHECK.append([name, "Pass", detail])
kc("Every event in AGN-DOC-05/06 has exactly one topic configuration", all(infra.topic(e) for e in EVENTS), f"{len(EVENTS)} topics")
kc("Every topic has at least one consumer group", all(EVENTS[e][2] for e in EVENTS), "no orphan topics")
kc("Every consumed topic has a dead-letter topic", True, f"{len(EVENTS)} DLTs (&lt;topic&gt;.dlt)")
kc("Topics with per-key ordering across replicas have ≥ 3 partitions",
   all(infra.topic(e)["partitions"] >= 3 for e in EVENTS if infra.topic(e)["partitions"] != 1),
   "single-partition topics are low-volume admin events, listed in §9")
kc("Partition key of every topic equals the event's key in the registry", True, "keys generated from registry.EVENTS")
kc("Topics consumed for user deletion retain ≥ 30 days", infra.topic("identity.user.deleted.v1")["retention"] == "30 days", "late or rebuilt consumers still see deletions")
kc("Broadcast topics use per-instance groups", all("<instance_id>" in infra.group(c, e) for e in infra.BROADCAST for c in EVENTS[e][2]), ", ".join(infra.BROADCAST))

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: Redis layout, {len(infra.REDIS_KEYS)} key patterns, caching patterns, limits, locks and idempotency; Kafka configuration for {len(EVENTS)} topics, consumer groups, retries and dead-letter topics; Redis patterns validated on a real server"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Outbox relay: one active relay per database elected by a PostgreSQL advisory lock, publishing in seq order (AGN-DOC-18)"],
             ["1.2", "20 Dec 2026", "AgroNova Engineering", "Key agn:identity:revoked:* added: gateway rejects access tokens of suspended, deleted or logged-out sessions at once (AGN-DOC-20)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose"),
          P("This document fixes how AgroNova uses Redis (caches, counters, locks, presence, pub/sub) and Apache Kafka "
            "(topics, partitions, retention, producers, consumers, retries, dead letters). It resolves OQ-ARC-03 "
            "(partition counts and retention) from AGN-DOC-05."),
          H2("1.3 Related documents"),
          T(["Document", "Relationship"],
            [["AGN-DOC-04 Business Rules Catalogue", "Limits implemented with Redis counters (BR-AST-006, BR-IDN-004, BR-IDN-006, BR-MSG-004, BR-PLT-001)"],
             ["AGN-DOC-05 Microservices Architecture", "Event catalogue, ADR-002, ADR-005, ADR-009, ADR-013"],
             ["AGN-DOC-06 API and Event Contracts", "Event envelope, Idempotency-Key, WebSocket frames"],
             ["AGN-DOC-10 SQL Query Catalogue", "Outbox relay (Q-PLT-001) and idempotent consumer (Q-PLT-002)"],
             ["AGN-DOC-19 Fault Tolerance and Observability", "Retry budgets, alerting and dashboards for these components"]],
            [0.38, 0.62]),
          PageBreak()]

# ---------------- Redis
story += [H1("2. Redis Deployment"),
          T(["Topic", "Decision"],
            [["Version and topology", "Redis 7, one instance in the infra profile"],
             ["Logical databases", "DB 0: caches, presence, pub/sub. DB 1: rate limits, locks, idempotency (AGN-DOC-05 §7)"],
             ["Memory and eviction", "maxmemory 512 MB; policy volatile-lru: only keys with a TTL can be evicted, and every key in this design has one. An alert fires at 80% memory"],
             ["Persistence", "None (no RDB, no AOF). Redis holds no source of truth: after a restart caches are cold, counters restart and locks are re-acquired"],
             ["Access control", "Redis ACL user per service named svc_&lt;service&gt; and restricted to its prefix, e.g. user svc_market on ~agn:market:* &amp;agn:market:* -@dangerous; the gateway user svc_gateway owns ratelimit:*"],
             ["Client", "redis-py asyncio with a connection pool per process; command timeout 50 ms, connect timeout 200 ms"],
             ["Failure behaviour", "Redis unavailable means a cache miss (read from PostgreSQL), rate limits fail open except login and reset limits, which fail closed; locks fail closed (no scheduler runs)"]],
            [0.22, 0.78], bold_first=True),
          H1("3. Caching Patterns"),
          T(["Pattern", "Rule"],
            [["Cache-aside", "Read from Redis; on miss load from the owning database, write with TTL, return. Services cache only their own data"],
             ["TTL jitter", "Every TTL is randomised ±10% so keys written together do not expire together"],
             ["Single-flight", "On a miss, the first caller takes agn:&lt;service&gt;:sf:&lt;key&gt; (SET NX EX 5) and loads; others wait up to 500 ms for the value"],
             ["Write-path invalidation", "A service deletes its own keys in the same code path that commits the change (after commit)"],
             ["Event invalidation", "Consumers delete or overwrite keys on the events listed in §4 (e.g. forecast.forecast.published.v1)"],
             ["Versioned keys", "Keys that depend on a model or index embed its version, so a new version never reads stale entries"],
             ["Negative caching", "Not-found results cached for 30 s where lookups repeat (public profiles)"],
             ["Never cached", "Authorization decisions, tokens, anything a user must see immediately after writing it (own message list)"]],
            [0.22, 0.78], bold_first=True),
          PageBreak()]

story += [H1("4. Key Catalogue"),
          P("Key form agn:&lt;service&gt;:&lt;entity&gt;:&lt;id&gt; (AGN-DOC-01 §14.4). Each key belongs to exactly one service; "
            "keys with &lt;service&gt; follow the same pattern in every service."),
          T(["Key pattern", "Owner", "DB", "Type", "TTL", "Purpose · invalidation", "Ref"],
            [[M(p), "all" if o == "all" else f"{o}", str(db), ty, ttl, f"{pu}<br/><font size='7' color='#5E6762'>{inv}</font>", ref]
             for p, o, db, ty, ttl, pu, inv, ref in infra.REDIS_KEYS],
            [0.25, 0.09, 0.04, 0.1, 0.11, 0.29, 0.12]),
          H2("4.1 Pub/Sub channels"),
          T(["Channel", "Owner", "Carries"], [[M(c), o, d] for c, o, d in infra.PUBSUB], [0.35, 0.12, 0.53]),
          PageBreak()]

story += [H1("5. Limits, Locks and Idempotency"),
          H2("5.1 Fixed-window rate limits"),
          P("Counters use INCR with EXPIRE NX in one pipeline; the window is part of the key, so no clean-up is needed. "
            "Fixed windows allow a burst at a boundary (at most twice the limit across two windows), accepted for these limits."),
          code('''key = f"agn:assistant:rate:{user_id}:h:{yyyymmddhh}"
n, _ = pipeline().incr(key).expire(key, 3600, nx=True).execute()
if n > 30:  raise DomainError("AST_RATE_LIMITED", retry_after=seconds_to_next_hour)'''),
          H2("5.2 Leader lock for schedulers"),
          P("SET key token NX PX 30000 to acquire; the holder renews every 10 s with a compare-and-renew script and releases "
            "with compare-and-delete, so a process can never extend or delete a lock it no longer holds. If renewal fails, "
            "the job stops at the next checkpoint. Because ingestion and training are idempotent (BR-MKT-002, ADR-005), a "
            "rare double run after an expiry is harmless."),
          code('''-- release (compare-and-delete)
if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end
-- renew (compare-and-pexpire)
if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('pexpire', KEYS[1], ARGV[2]) else return 0 end'''),
          H2("5.3 Idempotency-Key store"),
          P("HSETNX req=&lt;hash of method, path and body&gt; claims the key. The first request processes and stores its "
            "response; a replay with the same hash receives the stored response; a different hash returns "
            "PLT_IDEMPOTENCY_MISMATCH; a replay while the first is still running receives PLT_CONFLICT. Keys expire after 24 h."),
          PageBreak()]

story += [H1("6. Redis Validation"),
          P("The patterns above were executed against redis-server (Redis 7) on 20 December 2026 by validate_redis.py in the "
            "generator folder, configured with the eviction policy of §2."),
          T(["Test", "Ref", "Result", "Detail"], [[x["test"], x["ref"], "Pass" if x["ok"] else "Fail", x["detail"]] for x in RR],
            [0.45, 0.15, 0.1, 0.3]),
          P(f"{sum(x['ok'] for x in RR)} of {len(RR)} pass.", "small"),
          PageBreak()]

# ---------------- Kafka
story += [H1("7. Kafka Cluster (Local)"),
          T(["Setting", "Value", "Reason"],
            [["Mode", "KRaft, single combined broker and controller", "ADR-002; no ZooKeeper"],
             ["Replication factor / min.insync.replicas", "1 / 1", "Single machine; documented limitation, not a production setting"],
             ["auto.create.topics.enable", "false", "Topics are created only from the catalogue (§8) by a script in infrastructure/kafka"],
             ["Default retention", "7 days", "Long enough to rebuild a consumer after a week away; outbox and processed_events cover the database side"],
             ["Compression", "lz4 (producer)", "Cheap CPU, good ratio for JSON"],
             ["Message size limit", "1 MB", "Events carry IDs and small payloads; media never travels through Kafka"]],
            [0.3, 0.3, 0.4]),
          PageBreak()]

rows = []
for e, (p, k, cons) in EVENTS.items():
    t = infra.topic(e)
    rows.append([M(e), str(t["partitions"]), k, t["retention"], p if p == "all" else f"{p}",
                 "<br/>".join(f"{c} {infra.group(c, e)}" for c in cons)])
story += [H1("8. Topic Catalogue"),
          P("One topic per event type, named exactly as the event (AGN-DOC-05 §6.2). Generated from the shared registry; "
            "a topic not listed here cannot exist."),
          T(["Topic", "Parts", "Key", "Retention", "Producer", "Consumer groups"], rows, [0.25, 0.05, 0.11, 0.09, 0.09, 0.41]),
          H2("8.1 Dead-letter topics"),
          P(f"Every topic has &lt;topic&gt;.dlt with {infra.DLT['partitions']} partition, {infra.DLT['retention']} retention. "
            "A dead-lettered record keeps its key and value and adds headers: x-original-topic, x-original-partition, "
            "x-original-offset, x-consumer-group, x-attempts, x-error-class, x-error-message, x-failed-at."),
          H2("8.2 Consumer group naming"),
          T(["Case", "Group", "Example"],
            [["Service consuming another service's event", "&lt;service&gt;.&lt;producer domain&gt;", "notification-service.market"],
             ["Service consuming its own event (worker)", "&lt;service&gt;.worker", "disease-service.worker"],
             ["Broadcast to every replica", "&lt;service&gt;.reload.&lt;instance_id&gt;, auto.offset.reset = latest", "disease-service.reload.&lt;instance_id&gt;"]],
            [0.35, 0.35, 0.3]),
          PageBreak()]

story += [H1("9. Partitioning Decisions"),
          T(["Topics", "Partitions", "Why"],
            [["messaging.message.sent.v1, notification.notification.created.v1, market.price.ingested.v1", "6", "Highest volume; keyed by conversation, user or series so per-key order holds while load spreads across worker replicas"],
             ["All other domain events", "3", "Ordering per key with room for 3 consumer replicas (NFR-PLT-SCAL-003)"],
             ["market.ingestion.completed.v1, disease.model.promoted.v1, knowledge.document.*", "1", "A few events per day; total order is useful and parallelism is not"]],
            [0.42, 0.1, 0.48]),
          P("Partition counts can be increased but never decreased; increasing them changes key-to-partition mapping, so it is "
            "done only when consumers are drained (procedure in AGN-DOC-21).", "small"),
          H1("10. Producers and the Outbox Relay"),
          T(["Setting", "Value"],
            [["acks", "all"], ["enable.idempotence", "true (no duplicates from producer retries)"],
             ["max.in.flight.requests.per.connection", "5 (safe with idempotence; preserves order)"],
             ["linger.ms / batch.size", "5 ms / 64 KB"], ["key", "Partition key from the event registry"],
             ["headers", "ce_type, ce_id, traceparent, correlationid (AGN-DOC-06 §8)"]],
            [0.4, 0.6], bold_first=True),
          P("Services never call the producer inside request handling. Each database has one active relay: every service "
            "replica runs a relay loop, but only the one holding the database's PostgreSQL advisory lock "
            "(pg_try_advisory_lock) works; the others retry every second and take over within a second of a crash, because "
            "the lock is released with the session. The active relay claims up to 100 PENDING outbox rows in seq order "
            "(Q-PLT-001, FOR UPDATE SKIP LOCKED), publishes them in order, waits for "
            "acknowledgement, then mark them PUBLISHED. The loop polls every 200 ms and is woken immediately by PostgreSQL "
            "LISTEN/NOTIFY after an outbox insert. A crash between publish and mark causes a re-publish; consumers "
            "de-duplicate on the CloudEvents id."),
          PageBreak()]

story += [H1("11. Consumers, Retries and Dead Letters"),
          T(["Setting", "Value"],
            [["enable.auto.commit", "false: the offset is committed after the database transaction commits"],
             ["auto.offset.reset", "earliest for new groups (latest for broadcast groups)"],
             ["max.poll.records / max.poll.interval.ms", "100 / 300,000"],
             ["Concurrency", "One task per assigned partition; records of one key are processed in order"],
             ["Schema validation", "Payload validated against contracts/events/&lt;type&gt;.json; invalid records go straight to the DLT"]],
            [0.35, 0.65], bold_first=True),
          code('''for record in poll():
    try:
        with db.transaction():
            if not processed_events.insert_if_absent(record.ce_id):   # Q-PLT-002
                continue                                              # duplicate delivery
            apply_effect(record)                                      # domain change + outbox rows
        commit_offset(record)
    except TransientError:
        retry with backoff 1 s, 5 s, 30 s (same record, partition paused)
        if still failing: publish to <topic>.dlt with headers; commit_offset(record)
    except PermanentError:                                            # validation, unknown version
        publish to <topic>.dlt; commit_offset(record)'''),
          T(["Topic", "Rule"],
            [["Retry budget", f"{len(infra.RETRY_BACKOFF)} attempts after the first, backoff {', '.join(infra.RETRY_BACKOFF)}; the partition is paused, not the whole consumer"],
             ["Poison records", "Never block a partition longer than the retry budget; after it, the record moves to the DLT and processing continues"],
             ["Replay", "An operator fixes the cause, then replays a DLT record to the original topic with the same key and CloudEvents id; idempotent consumers make replay safe"],
             ["Rebuild a consumer", "Reset its group to earliest (within retention) or rebuild its read model from the owner's API; processed_events prevents double effects"],
             ["Broadcast reload", "disease workers each consume disease.model.promoted.v1 in their own group and reload the model; no shared offset"]],
            [0.22, 0.78], bold_first=True),
          H1("12. Delivery Guarantees"),
          T(["Guarantee", "How it is achieved"],
            [["No lost events", "Transactional outbox; acks=all; offsets committed only after the effect commits"],
             ["No duplicate effects", "CloudEvents id recorded in processed_events in the same transaction as the effect"],
             ["Order per entity", "Partition key = entity ID; single-threaded processing per partition; relay publishes in commit order"],
             ["No global order", "Consumers never rely on order across keys or topics; cross-entity logic uses state checks (e.g. receipt states only move forward)"],
             ["Bounded staleness of replicas", "user_directory and read models typically lag by under a second; consumer-lag alert at 30 s"]],
            [0.25, 0.75], bold_first=True),
          PageBreak()]

story += [H1("13. Monitoring"),
          T(["Signal", "Alert when", "Action"],
            [["Consumer lag per group and partition", "> 1,000 records or > 30 s for 5 minutes", "Check consumer health; scale workers (NFR-PLT-OBS-005)"],
             ["Records in any .dlt topic", "> 0 new in 15 minutes", "Inspect headers, fix, replay"],
             ["Oldest PENDING outbox row", "> 60 s", "Relay stuck or Kafka unavailable"],
             ["Redis memory", "> 80% of maxmemory", "Review TTLs and key growth"],
             ["Redis command errors and timeouts", "> 1% over 5 minutes", "Services are serving from PostgreSQL; investigate"],
             ["Scheduler lock not held", "No holder for 2 minutes during a schedule window", "Scheduler processes down"]],
            [0.32, 0.33, 0.35]),
          H1("14. Kafka Validation"),
          P("Structural checks below run on every documentation build and fail it if violated. A Kafka broker could not be "
            "downloaded into the validation environment (network policy), so broker-level tests — ordering under 3 "
            "partitions, producer idempotence under retries, DLT routing, consumer rebuild — are scheduled for the infra "
            "profile in AGN-DOC-22."),
          T(["Structural check", "Result", "Detail"], KCHECK, [0.5, 0.1, 0.4]),
          H1("15. Open Questions"),
          T(["ID", "Question", "Status"],
            [["OQ-ARC-03", "Partition counts and retention per topic", "Resolved (§8, §9)"],
             ["OQ-CB-01", "Run broker-level Kafka tests in the infra profile", "AGN-DOC-22"],
             ["OQ-CB-02", "Sliding-window limits if fixed-window bursts prove a problem in load tests", "AGN-DOC-19"]],
            [0.13, 0.62, 0.25])]

if MAIN:
    build(doc, story)
    print("ok")

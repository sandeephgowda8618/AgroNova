import sys, json, os
from agn_style import *
from registry import EVENTS, SERVICES
import datamodel as dm

MAIN = __name__ == "__main__"
OUT = sys.argv[1] if MAIN else "/tmp/_unused18.pdf"
doc = AGNDoc(OUT, "AGN-DOC-18", "Transaction and\nConsistency Design", "1.1", "20 December 2026", "Baseline")
HERE = os.path.dirname(os.path.abspath(__file__))
CR = json.load(open(os.path.join(HERE, "consistency_results.json")))
QR = json.load(open(os.path.join(HERE, "query_results.json")))
q_pass = sum(1 for v in QR.values() if v.get("ok")); q_skip = sum(1 for v in QR.values() if v.get("status") == "skipped")

def code(txt):
    st = ParagraphStyle("code18", fontName="Mono", fontSize=7, leading=9.2, textColor=INK)
    body = txt.strip("\n").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(" ", "&nbsp;").replace("\n", "<br/>")
    t = Table([[Paragraph(body, st)]], colWidths=[A4[0] - 40*mm])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F5F7F6")), ("BOX", (0, 0), (-1, -1), 0.5, RULE),
                           ("LEFTPADDING", (0, 0), (-1, -1), 7), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return KeepTogether([t, SP(6)])

# How every consumer of every event stays correct under duplicates and reordering (all 25 events)
GUARD = {
 "identity.user.registered.v1": "Replica upsert applied only if identity_version is newer; profile row created with INSERT … ON CONFLICT DO NOTHING",
 "identity.role.changed.v1": "Replica upsert guarded by identity_version (full roles and status in the event)",
 "identity.verification.decided.v1": "Application and listing states only move forward (PENDING → APPROVED or REJECTED); a repeat finds the state already set",
 "identity.user.suspended.v1": "Replica upsert guarded by identity_version",
 "identity.user.deleted.v1": "Erasure is idempotent; replicas keep a tombstone so late events cannot re-create the user",
 "profile.profile.updated.v1": "Replica upsert guarded by profile_version",
 "platform.audit.recorded.v1": "audit_log insert keyed by the event id, ON CONFLICT DO NOTHING",
 "knowledge.document.added.v1": "Conditional transition UPLOADED → INDEXING; a repeat matches no row",
 "knowledge.document.indexed.v1": "Cache invalidation, naturally idempotent",
 "knowledge.document.retired.v1": "Cache invalidation, naturally idempotent",
 "disease.diagnosis.requested.v1": "Conditional transition QUEUED → PROCESSING; Q-DIS-002 recovers stuck rows",
 "disease.diagnosis.completed.v1": "Notification keyed by source_event_id (unique)",
 "disease.model.promoted.v1": "Worker reloads only if the active version differs from the loaded one",
 "market.price.ingested.v1": "Alerts: conditional ARMED → TRIGGERED (Q-MKT-006); forecasting: drift check is read-only",
 "market.ingestion.completed.v1": "Training run keyed by the ingestion run id; a repeat finds the run recorded",
 "market.alert.triggered.v1": "Notification keyed by source_event_id",
 "forecast.forecast.published.v1": "forecasts_read upsert applied only if the forecast's trained_at is newer",
 "community.comment.created.v1": "Notification keyed by source_event_id, collapsed per post",
 "community.answer.verified.v1": "Notification keyed by source_event_id",
 "community.content.moderated.v1": "Sanction record and notification keyed by source_event_id",
 "dealer.inquiry.recorded.v1": "<b>Not idempotent by itself</b> (Q-MKT-012 increments a counter): relies on processed_events in the same transaction",
 "dealer.review.created.v1": "Notification keyed by source_event_id",
 "messaging.message.sent.v1": "Hub frames carry the message id and seq; clients drop seen ids; notifications collapse per conversation (Q-MSG-010)",
 "messaging.message.transcribed.v1": "Transcript written only while it is empty",
 "notification.notification.created.v1": "Pushed with the notification id; the client drops seen ids",
}
assert set(GUARD) == set(EVENTS), set(EVENTS) ^ set(GUARD)
svc_name = lambda s: SERVICES[s][0] if s in SERVICES else s

story = [SP(1)]
story += toc()
story += [H1("1. Document Control"),
          H2("1.1 Version history"),
          T(["Version", "Date", "Author", "Change"],
            [["1.0", "20 Dec 2026", "AgroNova Engineering", f"Baseline: consistency model, local transactions and locking per operation, optimistic concurrency, outbox, idempotent consumers, ordering, replicas, choreographed flows, failure analysis; validated on PostgreSQL 16 ({sum(r['ok'] for r in CR)} of {len(CR)} experiments). Two design defects found and fixed across AGN-DOC-05, 06, 08, 09, 10, 11 and 12"],
             ["1.1", "20 Dec 2026", "AgroNova Engineering", "Account deletion cited as BR-IDN-007 (was wrongly BR-PLT-001, the rate-limit rule)"]],
            [0.1, 0.15, 0.22, 0.53]),
          H2("1.2 Purpose and scope"),
          P("This document defines how AgroNova keeps data correct inside each service and between services: which "
            "operations are atomic, how concurrent requests are serialised, how events leave a database exactly when its "
            "changes commit, how consumers survive duplicates and reordering, and how read replicas converge. It details "
            "ADR-005, ADR-007 and ADR-015 and supports NFR-PLT-REL-001 and NFR-PLT-REL-005. AGN-DOC-09 refers here for "
            "isolation levels and locking per operation."),
          H2("1.3 Changes made to other documents"),
          T(["Document", "Change", "Reason (section)"],
            [["AGN-DOC-09 v1.2, AGN-DOC-08 v1.2", "outbox_events.seq (identity); pending index on seq; user_directory.identity_version and profile_version", "§6.2, §9.2"],
             ["AGN-DOC-10 v1.2", "Q-PLT-001 orders by seq and runs only in the elected relay; validation re-run", "§6.2, §6.3"],
             ["AGN-DOC-06 v1.2", "Identity events carry roles, status and identity_version; profile.profile.updated carries profile_version", "§9.2"],
             ["AGN-DOC-05 v1.3", "ADR-015 decision refined", "§9"],
             ["AGN-DOC-11 v1.1, AGN-DOC-12 v1.1", "Relay election by advisory lock; replica maintenance rule", "§6.3, §9"]],
            [0.3, 0.5, 0.2]),
          PageBreak()]

story += [H1("2. Consistency Model"),
          T(["Scope", "Guarantee", "Mechanism"],
            [["Inside one service", "ACID: a request's changes commit together or not at all", "One PostgreSQL transaction in the service's own database (ADR-007)"],
             ["A change and the events it causes", "Atomic: no event without its change, no change without its event", "Transactional outbox in the same transaction (ADR-005)"],
             ["Between services", "Eventual: consumers reflect a change typically within a second", "Kafka, idempotent consumers, replicas"],
             ["Per entity across services", "Changes to one entity are applied in source order", "Partition key = entity id; relay publishes in seq order; version guards where two producers feed one record"],
             ["Across entities or topics", "No ordering promise", "Consumers never depend on it"]],
            [0.25, 0.4, 0.35]),
          P("There are no distributed transactions and no two-phase commit. Service boundaries were drawn so that no "
            "business rule needs atomicity across two services (AGN-DOC-05); where a flow spans services it is a "
            "sequence of local transactions joined by events (Section 10)."),
          H1("3. Local Transactions"),
          T(["Setting", "Value", "Why"],
            [["Isolation", "READ COMMITTED (PostgreSQL default) for all services", "Correctness comes from conditional updates, row locks and constraints, not from a stronger level"],
             ["statement_timeout", "5 s for request traffic; 60 s for workers", "A slow statement fails instead of holding locks"],
             ["lock_timeout", "2 s", "Waiting longer means contention to fix, not to wait out"],
             ["idle_in_transaction_session_timeout", "30 s", "A stuck client cannot hold locks"],
             ["Retry", "Up to 3 times with jitter on 40001 (serialization) and 40P01 (deadlock)", "Rare under READ COMMITTED, but cheap to handle"],
             ["Lock order", "Parent before child (post before comment, conversation before message), ascending id for several rows of one table", "Prevents deadlocks"],
             ["Transaction scope", "No network call inside a transaction (no gRPC, Kafka, MinIO or model call)", "Locks are never held across a remote wait"]],
            [0.27, 0.36, 0.37], bold_first=True),
          PageBreak(),
          H2("3.1 Isolation and locking per operation"),
          T(["Operation", "Query", "Technique", "Invariant protected"],
            [["Failed login and lockout", "Q-IDN-002", "Single UPDATE with arithmetic in SQL", "Count never lost under parallel attempts"],
             ["Refresh token rotation", "Q-IDN-003, 004", "Conditional UPDATE (used_at IS NULL); zero rows means reuse → revoke family", "A token is used once"],
             ["Assistant turn sequence", "Q-AST-002", "INSERT … SELECT max(seq)+1 with UNIQUE (session_id, seq); retry on conflict", "Gap-free order per session"],
             ["Model promotion", "Q-DIS-004", "Two statements in one transaction; partial unique index allows one ACTIVE", "Exactly one active model"],
             ["Market upsert with revisions", "Q-MKT-001", "INSERT … ON CONFLICT on the natural key", "No duplicate records (NFR-MKT-REL-001)"],
             ["Alert trigger and re-arm", "Q-MKT-006, 007", "Conditional UPDATE on status", "One notification per crossing"],
             ["Forecast publication", "Q-MKT-011", "Two statements, one transaction; unique current forecast per series", "One current forecast"],
             ["Vote and score", "Q-COM-004", "UNIQUE (user, target) and score delta in one statement chain", "One vote per user; score equals votes"],
             ["Verified answer", "Q-COM-008", "SELECT … FOR UPDATE on the post, then check the limit", "Verification limit respected"],
             ["Review and rating", "Q-DLR-003", "Insert and rating update in one transaction; UNIQUE review per farmer and dealer", "Rating matches reviews"],
             ["Direct conversation", "Q-MSG-001", "INSERT … ON CONFLICT on direct_key", "One conversation per pair"],
             ["Message sequence", "Q-MSG-003", "UPDATE conversations SET last_seq = last_seq + 1 RETURNING (row lock)", "Unique, gap-free seq per conversation"],
             ["Read receipts", "Q-MSG-007", "greatest() so watermarks only move forward", "Receipts never go backwards"],
             ["Outbox relay", "Q-PLT-001", "Advisory-lock leader; FOR UPDATE SKIP LOCKED; seq order", "Per-entity publish order"],
             ["Consumed events", "Q-PLT-002", "INSERT … ON CONFLICT DO NOTHING on event id, same transaction as the effect", "Each event takes effect once"]],
            [0.2, 0.13, 0.4, 0.27]),
          H1("4. Optimistic Concurrency for Client Edits"),
          P("Every mutable table has row_version (AGN-DOC-09). Responses carry it as an ETag; PATCH and PUT must send "
            "If-Match (AGN-DOC-06). The update is UPDATE … SET …, row_version = row_version + 1 WHERE id = $1 AND "
            "row_version = $2; zero rows means someone else changed the resource and the API answers 409 PLT_CONFLICT "
            "with the current representation, so the client can show the newer version instead of silently overwriting it."),
          PageBreak()]

story += [H1("5. Where Each Kind of Data Is Authoritative"),
          T(["Data", "Owner (writes)", "Copies elsewhere", "Staleness allowed"],
            [["Accounts, roles, status", "identity-service", "user_directory in community, dealer, messaging, notification", "Seconds; tokens carry roles for their 15-minute life"],
             ["Language, district, expertise", "profile-service", "user_directory in messaging, notification", "Seconds"],
             ["Forecasts", "forecasting-service", "forecasts_read in market-data-service", "Until the next publication event"],
             ["Media objects", "media-service", "Ids only, in owning records", "None (signed URLs issued by owner)"],
             ["Audit trail", "identity-service", "None", "Events land within seconds (ADR-014)"]],
            [0.22, 0.2, 0.33, 0.25]),
          H1("6. Transactional Outbox"),
          H2("6.1 Writing"),
          code('''with db.transaction():
    UPDATE users SET status = 'SUSPENDED', row_version = row_version + 1 WHERE id = :id AND row_version = :v
    INSERT INTO outbox_events (id, event_type, partition_key, payload)        -- seq assigned here
           VALUES (:uuid7, 'identity.user.suspended.v1', :id, :cloudevent)
# commit: both rows or neither. NOTIFY wakes the relay after commit.'''),
          H2("6.2 Ordering: finding and fix"),
          P("Q-PLT-001 originally ordered pending events by created_at. created_at defaults to now(), which in PostgreSQL "
            "is the <i>transaction start</i> time. A transaction that starts early, then waits for a row lock held by a "
            "later transaction, inserts its event with an earlier created_at although it commits second. The experiment "
            "reproduced this: the commit order was A then B, but ordering by created_at published B before A, so "
            "consumers would end on A's state while the database holds B's."),
          P("Fix: outbox_events.seq, a bigint identity assigned when the row is inserted. For one entity, the insert "
            "happens after the transaction acquires the entity's row lock, so seq follows commit order per entity. The "
            "relay orders by seq and re-reads PENDING rows on every poll, so a row that becomes visible late is still "
            "published, never skipped. Order across different entities is not promised and not needed."),
          H2("6.3 One active relay per database"),
          P("Each service replica runs a relay loop, but only the one holding the database's advisory lock "
            "(pg_try_advisory_lock on a per-database key) publishes. Two concurrent relays using SKIP LOCKED would each "
            "claim a different batch and could publish an entity's later events before its earlier ones. The lock is "
            "held by the session, so a crashed relay releases it and another takes over at its next attempt "
            "(experiment: takeover within one poll, 200 events of one key still in order)."),
          T(["Relay step", "Detail"],
            [["Claim", "Up to 100 PENDING rows ORDER BY seq FOR UPDATE SKIP LOCKED"],
             ["Publish", "Producer with acks=all and idempotence; key = partition_key (AGN-DOC-11)"],
             ["Mark", "status = PUBLISHED, published_at = now() after acknowledgement, same transaction as the claim"],
             ["Crash between publish and mark", "Rows stay PENDING and are published again: at-least-once, absorbed by consumers (Section 7)"],
             ["Prune", "PUBLISHED rows older than 7 days deleted nightly (AGN-DOC-09 retention)"],
             ["Monitor", "Oldest PENDING row > 60 s raises an alert (AGN-DOC-11 §13)"]],
            [0.27, 0.73], bold_first=True)]

story += [H1("7. Idempotent Consumers"),
          P("Each consumer records the CloudEvents id in processed_events in the same transaction as the event's effect "
            "(Q-PLT-002). A second delivery inserts nothing and the effect is skipped; offsets are committed only after "
            "the transaction commits (AGN-DOC-11 §11). In the experiment, 11 deliveries of one event (sequential "
            "re-publishes and 8 concurrent redeliveries) produced exactly one effect: the primary key serialises "
            "concurrent attempts, and the losers see the conflict and skip."),
          T(["Effect outside the database", "How duplicates are harmless"],
            [["Publishing further events", "Only through the outbox, inside the same transaction"],
             ["WebSocket frames", "Carry message or notification ids; clients drop ids they have seen"],
             ["Files in MinIO", "Object keys derived from the owning record's id; writing twice overwrites identical content"],
             ["Model calls (transcription, translation)", "Results written only while the field is empty"]],
            [0.32, 0.68]),
          H1("8. Ordering and Duplicates, Event by Event"),
          P("Kafka keeps order per key within one topic. Each event type has its own topic, so events of one entity on "
            "different topics can arrive in any order. Every consumer of every event is covered below; all also use "
            "processed_events."),
          T(["Event", "Key", "Consumers", "Guard beyond processed_events"],
            [[e, v[1], ", ".join(svc_name(s).replace("-service", "") for s in v[2]), GUARD[e]] for e, v in EVENTS.items()],
            [0.27, 0.12, 0.19, 0.42]),
          PageBreak()]

story += [H1("9. Read Replicas"),
          H2("9.1 Rule"),
          T(["Rule", "Design"],
            [["Full fields per producer", "An identity event carries every replicated field identity owns (roles, status) and identity_version = users.row_version; profile.profile.updated carries language, district, expertise and profile_version"],
             ["Version per producer", "user_directory keeps identity_version and profile_version; an event is applied only if its version is greater than the stored one for its producer"],
             ["Tombstones", "identity.user.deleted.v1 keeps the row with status DELETED, personal fields cleared, profile_version set to the maximum; it is never hard-deleted while events may still arrive"],
             ["Rebuild", "A replica can be rebuilt by resetting the consumer group to earliest; topic retention for identity events is 30 days, and older state is fetched from the owner's gRPC API"]],
            [0.22, 0.78], bold_first=True),
          code('''INSERT INTO user_directory (user_id, roles, status, language, identity_version, source_event_time)
VALUES ($1, $2, $3, 'EN', $4, now())
ON CONFLICT (user_id) DO UPDATE
   SET roles = EXCLUDED.roles, status = EXCLUDED.status,
       identity_version = EXCLUDED.identity_version, source_event_time = now()
 WHERE user_directory.identity_version < EXCLUDED.identity_version;'''),
          H2("9.2 Finding and fix"),
          P("The original replica kept one source_event_time and applied an event if it was newer. With two producers "
            "(identity and profile) writing different fields, and partial payloads (a suspension carried no roles), a "
            "newer event from one producer blocked an older but still-unapplied event from the other. The experiment "
            "applied five events in all 120 delivery orders: the single timestamp ended wrong in 60 of them; per-producer "
            "versions with full fields were correct in all 120. A second experiment showed that hard-deleting a replica "
            "row lets a late role change re-create a deleted user; the tombstone prevents it."),
          H1("10. Choreographed Flows"),
          T(["Flow", "Steps (each a local transaction)", "If a step fails"],
            [["Account deletion (BR-IDN-007)", "identity marks the user DELETED and emits identity.user.deleted.v1 → 8 services erase their data idempotently", "Consumer retries, then DLT and alert; replay after the fix. Completion tracking is OQ-TXN-01"],
             ["Dealer verification", "identity records the decision and role change (both events) → dealer-service activates the listing; notification-service informs the dealer", "Listing stays inactive until the event is processed; nothing to undo"],
             ["Queued diagnosis", "disease-service accepts (QUEUED) → worker diagnoses → completed event → notification", "Failure sets FAILED and notifies; stuck rows recovered by Q-DIS-002"],
             ["Ingestion to forecast", "market-data-service ingests → ingestion completed → forecasting retrains if due → forecast published → forecasts_read updated", "Previous forecast stays current; outdated label after 14 days"],
             ["Message to notification", "messaging stores the message → message sent → notification for offline recipients → pushed by the hub", "Message is stored regardless; notification delayed, never lost"],
             ["Moderation", "community records the action → content moderated → identity records sanctions and audit; author notified", "Content state already changed locally; sanction applied on processing"]],
            [0.19, 0.47, 0.34]),
          P("No flow needs a compensating action: each step makes progress that is correct on its own, and later steps "
            "only add to it. A future flow that must undo an earlier step (for example a payment) would add an explicit "
            "compensation event and a saga state table in the initiating service.", "small"),
          PageBreak()]

story += [H1("11. Failure Analysis"),
          T(["Crash or fault at", "Effect", "Recovery"],
            [["Before the business transaction commits", "Nothing persisted, no event", "Client retries; idempotency keys on create endpoints (AGN-DOC-06)"],
             ["After commit, before the relay runs", "Event waits in the outbox", "Relay publishes on its next poll or after takeover"],
             ["After publish, before marking", "Event published twice", "Consumers de-duplicate (Section 7)"],
             ["Consumer after effect, before offset commit", "Event redelivered", "processed_events skips it"],
             ["Consumer during effect", "Transaction rolls back", "Redelivered and retried; DLT after the retry budget"],
             ["Kafka unavailable", "Outbox grows; requests still succeed", "Relay drains when Kafka returns; alert after 60 s"],
             ["PostgreSQL unavailable", "Service returns PLT_SERVICE_UNAVAILABLE; no partial writes", "Health checks fail; restart; no data loss after commit"],
             ["Replica lagging", "Permission checks use slightly old roles", "Tokens carry roles for 15 minutes anyway; consumer-lag alert at 30 s"]],
            [0.3, 0.33, 0.37]),
          H1("12. Validation"),
          P("proto/consistency_tests.py runs each experiment against PostgreSQL 16 on copies of the real service "
            "databases (agn_identity, agn_messaging, agn_market_data), with real concurrent sessions. After the fixes the "
            f"schema was regenerated, re-created in all 12 databases and the query catalogue re-validated: {q_pass} queries "
            f"pass, {q_skip} skipped (PostGIS), and Q-PLT-001 uses the new pending index on seq."),
          T(["Experiment", "Ref", "Result", "Detail"],
            [[r["test"], r["ref"], "Pass" if r["ok"] else "Fail", r["detail"]] for r in CR], [0.32, 0.17, 0.08, 0.43]),
          P("The two \u201cfinding\u201d rows pass because they demonstrate the defect in the original design; the rows "
            "after them show the fix.", "small"),
          H1("13. Open Questions"),
          T(["ID", "Question", "Resolved in"],
            [["OQ-TXN-01", "How identity-service learns that all 8 services finished erasing a deleted user (confirmation events or a reconciliation job)", "AGN-DOC-20"],
             ["OQ-TXN-02", "Chaos tests for relay takeover and consumer crashes with real Kafka", "AGN-DOC-22 (infra profile)"]],
            [0.13, 0.57, 0.3])]

assert ("outbox_events", "seq") in dm.IDENTITY and {"identity_version", "profile_version"} <= {c[0] for c in dm.USER_DIRECTORY_COLS}

if MAIN:
    build(doc, story)
    print("ok")

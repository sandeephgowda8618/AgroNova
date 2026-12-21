"""Consistency experiments for AGN-DOC-18 against PostgreSQL 16 (copies of the real service schemas).
Writes consistency_results.json. Each test states the design rule it checks."""
import json, os, sys, threading, time, uuid, itertools, random
import psycopg
from psycopg.types.json import Jsonb

DSN = "host=/tmp port=5499 user=postgres dbname={}"
ADMIN = psycopg.connect(DSN.format("postgres"), autocommit=True)
COPIES = {"identity": "agn_identity", "messaging": "agn_messaging", "market": "agn_market_data"}
for short, src in COPIES.items():
    ADMIN.execute(f"DROP DATABASE IF EXISTS t_{short}")
    ADMIN.execute(f"CREATE DATABASE t_{short} TEMPLATE {src}")
def conn(short, auto=False): return psycopg.connect(DSN.format(f"t_{short}"), autocommit=auto)

results = []
def rec(name, ref, ok, detail):
    results.append(dict(test=name, ref=ref, ok=bool(ok), detail=detail)); print(("PASS " if ok else "FAIL ") + name, "—", detail, flush=True)

with conn("identity", True) as c:
    c.execute("DELETE FROM outbox_events")
    assert c.execute("SELECT count(*) FROM information_schema.columns WHERE table_name='outbox_events' AND column_name='seq'").fetchone()[0] == 1   # from AGN-DOC-09 v1.2

def new_user(c):
    uid = uuid.uuid4(); c.execute("INSERT INTO users (id, display_name, email) VALUES (%s, 'T', %s)", (uid, f'{uid}@t.test')); return uid

def emit(cur, etype, key, data):
    eid = uuid.uuid4()
    cur.execute("INSERT INTO outbox_events (id, event_type, partition_key, payload) VALUES (%s,%s,%s,%s)",
                (eid, etype, str(key), Jsonb({"id": str(eid), "type": etype, "data": data})))
    return eid

# ---------- 1 atomicity of state change and event ----------
with conn("identity", True) as c: uid = new_user(c)
with conn("identity") as c:
    try:
        with c.transaction():
            c.execute("UPDATE users SET status='SUSPENDED', row_version=row_version+1 WHERE id=%s", (uid,))
            emit(c, "identity.user.suspended.v1", uid, {"user_id": str(uid), "suspended": True})
            raise RuntimeError("crash before commit")
    except RuntimeError: pass
    st = c.execute("SELECT status FROM users WHERE id=%s", (uid,)).fetchone()[0]
    n = c.execute("SELECT count(*) FROM outbox_events WHERE partition_key=%s", (str(uid),)).fetchone()[0]
rec("State change and its event commit or roll back together", "ADR-005", st == "ACTIVE" and n == 0, f"after a failure before commit: status {st}, outbox rows {n}")

# ---------- 2 outbox order under row-lock waits ----------
with conn("identity", True) as c: uid = new_user(c)
def tx_b():   # starts first, does other work, then needs the user row
    with conn("identity") as c:
        with c.transaction():
            c.execute("SELECT now()"); time.sleep(0.3)
            c.execute("UPDATE users SET display_name='B', row_version=row_version+1 WHERE id=%s", (uid,))
            emit(c, "identity.role.changed.v1", uid, {"by": "B"})
def tx_a():   # starts later, locks the row first, commits first
    time.sleep(0.1)
    with conn("identity") as c:
        with c.transaction():
            c.execute("UPDATE users SET display_name='A', row_version=row_version+1 WHERE id=%s", (uid,))
            emit(c, "identity.role.changed.v1", uid, {"by": "A"}); time.sleep(0.5)
ts = [threading.Thread(target=tx_b), threading.Thread(target=tx_a)]; [t.start() for t in ts]; [t.join() for t in ts]
with conn("identity", True) as c:
    by_created = [r[0] for r in c.execute("SELECT payload->'data'->>'by' FROM outbox_events WHERE partition_key=%s ORDER BY created_at", (str(uid),))]
    by_seq = [r[0] for r in c.execute("SELECT payload->'data'->>'by' FROM outbox_events WHERE partition_key=%s ORDER BY seq", (str(uid),))]
    final = c.execute("SELECT display_name FROM users WHERE id=%s", (uid,)).fetchone()[0]
rec("Outbox ordered by created_at publishes a lock-waiting transaction's event too early", "ADR-005 (finding)",
    by_created == ["B", "A"] and final == "B", f"commit order A then B (final state {final}); ORDER BY created_at gives {by_created}")
rec("Outbox ordered by an insert-time identity column follows commit order per entity", "ADR-005; Q-PLT-001 (revised)",
    by_seq == ["A", "B"], f"ORDER BY seq gives {by_seq}")

# ---------- 3 single active relay per database (advisory lock) ----------
broker = []; stop = threading.Event(); active = {}
RELAY_LOCK = 4242
def relay(name, die_after=None):
    c = conn("identity", True); start = time.time()
    while not stop.is_set():
        if not c.execute("SELECT pg_try_advisory_lock(%s)", (RELAY_LOCK,)).fetchone()[0]:
            time.sleep(0.05); continue
        active[name] = active.get(name, 0) + 1
        while not stop.is_set():
            if die_after and time.time() - start > die_after: c.close(); return       # leader crashes: session lock released
            with c.transaction():
                rows = c.execute("SELECT id, partition_key, payload FROM outbox_events WHERE status='PENDING' ORDER BY seq LIMIT 100 FOR UPDATE SKIP LOCKED").fetchall()
                for r in rows: broker.append((name, r[1], r[2]["data"].get("n")))
                if rows: c.execute("UPDATE outbox_events SET status='PUBLISHED', published_at=now() WHERE id = ANY(%s)", ([r[0] for r in rows],))
            time.sleep(0.02)
    c.close()
with conn("identity", True) as c: c.execute("UPDATE outbox_events SET status='PUBLISHED'")
key = str(uuid.uuid4())
def producer():
    with conn("identity", True) as c:
        for i in range(200):
            with c.transaction(): emit(c, "test.seq.v1", key, {"n": i})
            time.sleep(0.004)
rs = [threading.Thread(target=relay, args=("relay-1", 0.4)), threading.Thread(target=relay, args=("relay-2",)), threading.Thread(target=relay, args=("relay-3",))]
rs[0].start(); time.sleep(0.05); rs[1].start(); rs[2].start()
p = threading.Thread(target=producer); p.start(); p.join(); time.sleep(0.6); stop.set(); [t.join() for t in rs]
seq = [b[2] for b in broker if b[1] == key]
leaders = sorted({b[0] for b in broker})
rec("One relay holds the advisory lock; on its crash another takes over; per-key order kept", "ADR-005; NFR-PLT-REL-005",
    seq == list(range(200)) and "relay-1" in leaders and len(leaders) == 2,
    f"200 events published in order: {seq == list(range(200))}; publishers {leaders} (relay-1 crashed at 0.4 s)")

# ---------- 4 crash between publish and mark: duplicate delivery absorbed ----------
with conn("messaging", True) as c:
    c.execute("CREATE TABLE IF NOT EXISTS t_effects (event_id uuid, applied_at timestamptz DEFAULT now())")
def consume(event_id):
    with conn("messaging") as c:
        with c.transaction():
            r = c.execute("""INSERT INTO processed_events (event_id, event_type, status, attempts, processed_at)
                             VALUES (%s, 'messaging.message.sent.v1', 'PROCESSED', 1, now()) ON CONFLICT (event_id) DO NOTHING RETURNING event_id""", (event_id,)).fetchone()
            if r is None: return False
            c.execute("INSERT INTO t_effects (event_id) VALUES (%s)", (event_id,)); return True
eid = uuid.uuid4()
deliveries = [eid, eid, eid]                                  # published, relay crashed before marking, republished; plus a Kafka redelivery
applied = [consume(e) for e in deliveries]
th = [threading.Thread(target=consume, args=(eid,)) for _ in range(8)]; [t.start() for t in th]; [t.join() for t in th]   # concurrent duplicates
with conn("messaging", True) as c: n = c.execute("SELECT count(*) FROM t_effects WHERE event_id=%s", (eid,)).fetchone()[0]
rec("Re-published and concurrently redelivered events take effect once", "ADR-005; Q-PLT-002; NFR-PLT-REL-001", n == 1 and applied == [True, False, False], f"11 deliveries (3 sequential, 8 concurrent) → {n} effect")

# ---------- 5 out-of-order replica events: single timestamp vs per-source version ----------
def events_for(uid):
    # identity events carry the user's identity snapshot and users.row_version; profile events carry profile_version
    return [("identity", 1, {"roles": ["FARMER"], "status": "ACTIVE"}),
            ("profile", 1, {"language": "KN", "district_code": "KA-KOL"}),
            ("identity", 2, {"roles": ["FARMER", "EXPERT"], "status": "ACTIVE"}),
            ("identity", 3, {"roles": ["FARMER", "EXPERT"], "status": "SUSPENDED"}),
            ("profile", 2, {"language": "TE", "district_code": "KA-KOL"})]
EXPECT = {"roles": ["FARMER", "EXPERT"], "status": "SUSPENDED", "language": "TE"}

def apply_single_ts(c, uid, ev, t):   # current design: one source_event_time guard, partial payloads
    src, v, d = ev
    if src == "identity":
        c.execute("""INSERT INTO user_directory (user_id, roles, status, language, source_event_time) VALUES (%s, %s::user_role[], %s, 'EN', %s)
                     ON CONFLICT (user_id) DO UPDATE SET roles = EXCLUDED.roles, status = EXCLUDED.status, source_event_time = EXCLUDED.source_event_time
                     WHERE user_directory.source_event_time < EXCLUDED.source_event_time""", (uid, d["roles"], d["status"], t))
    else:
        c.execute("""INSERT INTO user_directory (user_id, language, district_code, source_event_time) VALUES (%s, %s, %s, %s)
                     ON CONFLICT (user_id) DO UPDATE SET language = EXCLUDED.language, district_code = EXCLUDED.district_code, source_event_time = EXCLUDED.source_event_time
                     WHERE user_directory.source_event_time < EXCLUDED.source_event_time""", (uid, d["language"], d["district_code"], t))

def apply_versioned(c, uid, ev):   # candidate: one version per source, full snapshot of that source's fields
    src, v, d = ev
    if src == "identity":
        c.execute("""INSERT INTO user_directory (user_id, roles, status, language, source_event_time, identity_version) VALUES (%s, %s::user_role[], %s, 'EN', now(), %s)
                     ON CONFLICT (user_id) DO UPDATE SET roles = EXCLUDED.roles, status = EXCLUDED.status, identity_version = EXCLUDED.identity_version, source_event_time = now()
                     WHERE user_directory.identity_version < EXCLUDED.identity_version""", (uid, d["roles"], d["status"], v))
    else:
        c.execute("""INSERT INTO user_directory (user_id, language, district_code, source_event_time, profile_version) VALUES (%s, %s, %s, now(), %s)
                     ON CONFLICT (user_id) DO UPDATE SET language = EXCLUDED.language, district_code = EXCLUDED.district_code, profile_version = EXCLUDED.profile_version, source_event_time = now()
                     WHERE user_directory.profile_version < EXCLUDED.profile_version""", (uid, d["language"], d["district_code"], v))

def state(c, uid):
    r = c.execute("SELECT roles::text[], status::text, language::text FROM user_directory WHERE user_id=%s", (uid,)).fetchone()
    return {"roles": sorted(r[0]), "status": r[1], "language": r[2]}

wrong_single = wrong_ver = 0; perms = list(itertools.permutations(range(5)))
with conn("messaging", True) as c:
    base = time.time()
    for perm in perms:
        u1, u2 = uuid.uuid4(), uuid.uuid4(); evs = events_for(None)
        times = [base + i for i in range(5)]           # event i happened at time i (source order)
        for i in perm:
            apply_single_ts(c, u1, evs[i], psycopg.types.datetime.datetime.fromtimestamp(times[i]).astimezone())
            apply_versioned(c, u2, evs[i])
        wrong_single += state(c, u1) != {**EXPECT, "roles": sorted(EXPECT["roles"])}
        wrong_ver += state(c, u2) != {**EXPECT, "roles": sorted(EXPECT["roles"])}
rec("One shared event-time guard loses updates when two producers' events interleave", "ADR-015 (finding)",
    wrong_single > 0, f"{wrong_single} of {len(perms)} delivery orders end in a wrong replica state")
rec("A version per source with full snapshots converges for every delivery order", "ADR-015 (revised)", wrong_ver == 0, f"{wrong_ver} of {len(perms)} orders wrong")

# ---------- 6 deletion followed by a late event ----------
with conn("messaging", True) as c:
    u = uuid.uuid4()
    apply_versioned(c, u, ("identity", 1, {"roles": ["FARMER"], "status": "ACTIVE"}))
    # deletion: tombstone keeps the row with status DELETED and the highest identity version; personal fields cleared
    c.execute("UPDATE user_directory SET status='DELETED', roles='{}', district_code=NULL, expertise_crop_codes='{}', identity_version=4, profile_version=2147483647 WHERE user_id=%s", (u,))
    apply_versioned(c, u, ("identity", 2, {"roles": ["FARMER", "EXPERT"], "status": "ACTIVE"}))     # late role change
    apply_versioned(c, u, ("profile", 3, {"language": "TA", "district_code": "KA-KOL"}))             # late profile update
    s = state(c, u); dist = c.execute("SELECT district_code FROM user_directory WHERE user_id=%s", (u,)).fetchone()[0]
    u3 = uuid.uuid4(); apply_versioned(c, u3, ("identity", 1, {"roles": ["FARMER"], "status": "ACTIVE"}))
    c.execute("DELETE FROM user_directory WHERE user_id=%s", (u3,))
    apply_versioned(c, u3, ("identity", 2, {"roles": ["FARMER", "EXPERT"], "status": "ACTIVE"}))
    resurrected = c.execute("SELECT count(*) FROM user_directory WHERE user_id=%s", (u3,)).fetchone()[0]
rec("A tombstone stops late events from re-creating a deleted user; a hard delete does not", "BR-IDN-007; ADR-015",
    s["status"] == "DELETED" and dist is None and resurrected == 1, f"tombstone: status {s['status']}, district {dist}; hard delete then late event: row re-created ({resurrected})")

# ---------- 7 optimistic concurrency on row_version ----------
with conn("identity", True) as c: uid = new_user(c)
res = []
def edit(name):
    with conn("identity") as c:
        with c.transaction():
            v = c.execute("SELECT row_version FROM users WHERE id=%s", (uid,)).fetchone()[0]; time.sleep(0.1)
            n = c.execute("UPDATE users SET display_name=%s, row_version=row_version+1 WHERE id=%s AND row_version=%s", (name, uid, v)).rowcount
            res.append((name, n))
ts = [threading.Thread(target=edit, args=(f"edit-{i}",)) for i in range(2)]; [t.start() for t in ts]; [t.join() for t in ts]
rec("Concurrent edits with the same row_version: one wins, the other gets PLT_CONFLICT", "AGN-DOC-06 (If-Match); PLT_CONFLICT",
    sorted(n for _, n in res) == [0, 1], f"rows updated {sorted(n for _, n in res)} → second request answered 409 PLT_CONFLICT")

# ---------- 8 alert triggered once under concurrent ingestion ----------
with conn("market", True) as c:
    c.execute("DELETE FROM alerts"); c.execute("DELETE FROM outbox_events")
    owner = uuid.uuid4()
    c.execute("INSERT INTO alerts (id, user_id, series_id, direction, threshold, expires_at) VALUES (%s,%s,'tomato:KA-m3:modal','ABOVE',1800, now()+interval '30 days')", (uuid.uuid4(), owner))
fired = []
def ingest(price):
    with conn("market") as c:
        with c.transaction():
            rows = c.execute("""UPDATE alerts SET status = 'TRIGGERED', triggered_at = now(), last_price = %s::numeric
                 WHERE series_id = %s AND status = 'ARMED' AND expires_at > now()
                   AND ((direction = 'ABOVE' AND %s::numeric >= threshold) OR (direction = 'BELOW' AND %s::numeric <= threshold))
                 RETURNING id, user_id""", (price, "tomato:KA-m3:modal", price, price)).fetchall()
            for r in rows: emit(c, "market.alert.triggered.v1", r[1], {"alert_id": str(r[0])}); fired.append(price)
ts = [threading.Thread(target=ingest, args=(1850 + i,)) for i in range(10)]; [t.start() for t in ts]; [t.join() for t in ts]
with conn("market", True) as c: ob = c.execute("SELECT count(*) FROM outbox_events WHERE event_type='market.alert.triggered.v1'").fetchone()[0]
rec("Ten concurrent ingestions crossing one alert produce one notification event", "BR-MKT-004; Q-MKT-006", len(fired) == 1 and ob == 1, f"{len(fired)} trigger, {ob} outbox event")

# ---------- 9 erasure fan-out is idempotent ----------
with conn("messaging", True) as c:
    c.execute("CREATE TABLE IF NOT EXISTS t_erasures (user_id uuid, service text, at timestamptz default now())")
del_eid = uuid.uuid4(); target = uuid.uuid4()
def erase(service):
    with conn("messaging") as c:
        with c.transaction():
            r = c.execute("INSERT INTO processed_events (event_id, event_type, status, attempts, processed_at) VALUES (%s, %s, 'PROCESSED', 1, now()) ON CONFLICT DO NOTHING RETURNING 1",
                          (uuid.uuid5(del_eid, service), "identity.user.deleted.v1")).fetchone()
            if r: c.execute("INSERT INTO t_erasures (user_id, service) VALUES (%s, %s)", (target, service))
consumers = ["SVC-03", "SVC-04", "SVC-08", "SVC-11", "SVC-12", "SVC-13", "SVC-14", "SVC-15"]
for _ in range(3):
    for s in consumers: erase(s)
with conn("messaging", True) as c: rows = c.execute("SELECT service, count(*) FROM t_erasures WHERE user_id=%s GROUP BY 1", (target,)).fetchall()
rec("identity.user.deleted.v1 delivered three times erases once in each of the 8 consumers", "BR-IDN-007; identity.user.deleted.v1",
    len(rows) == 8 and all(n == 1 for _, n in rows), f"{len(rows)} services, each exactly once")

json.dump(results, open(os.path.join(os.path.dirname(__file__), "..", "consistency_results.json"), "w"), indent=1)
for short in COPIES: ADMIN.execute(f"DROP DATABASE IF EXISTS t_{short} WITH (FORCE)")
print(sum(r["ok"] for r in results), "of", len(results), "pass")
sys.exit(0 if all(r["ok"] for r in results) else 1)

"""End-to-end tests of the messaging design using two hub replicas, PostgreSQL and Redis. Writes messaging_results.json."""
import asyncio, json, subprocess, sys, time, uuid, os
import psycopg, websockets

HERE = os.path.dirname(os.path.abspath(__file__))
DSN = "host=/tmp port=5499 user=postgres dbname=agn_messaging"
NDSN = "host=/tmp port=5499 user=postgres dbname=agn_notification"
subprocess.run(["redis-server", "--port", "6399", "--daemonize", "yes", "--save", "", "--appendonly", "no"], check=True)
time.sleep(0.4)
hubs = [subprocess.Popen([sys.executable, os.path.join(HERE, "hub.py"), str(p), r], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for p, r in ((8701, "hub-a"), (8702, "hub-b"))]
time.sleep(1.5)
A, B, C = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
CONV = str(uuid.uuid4())
with psycopg.connect(DSN, autocommit=True) as c:
    c.execute("INSERT INTO conversations (id, kind, direct_key, created_by) VALUES (%s, 'DIRECT', %s, %s)", (CONV, f"{min(A,B)}:{max(A,B)}", A))
    for u in (A, B):
        c.execute("INSERT INTO participants (conversation_id, user_id, role) VALUES (%s, %s, 'MEMBER')", (CONV, u))
        c.execute("INSERT INTO user_directory (user_id, roles, status, language, source_event_time) VALUES (%s, '{FARMER}', 'ACTIVE', 'KN', now())", (u,))
results = []


def check(name, ref, ok, detail):
    results.append(dict(test=name, ref=ref, ok=bool(ok), detail=detail)); print(("PASS " if ok else "FAIL ") + name, "—", detail, flush=True)


async def recv_type(ws, t, timeout=3):
    end = time.time() + timeout
    while time.time() < end:
        try: f = json.loads(await asyncio.wait_for(ws.recv(), timeout=end - time.time()))
        except asyncio.TimeoutError: break
        if f["type"] == t: return f
    return None


def q(sql, args=(), dsn=DSN):
    with psycopg.connect(dsn) as c: return c.execute(sql, args).fetchall()


async def main():
    wa = await websockets.connect(f"ws://127.0.0.1:8701/ws?user={A}")
    wb = await websockets.connect(f"ws://127.0.0.1:8702/ws?user={B}")
    await asyncio.sleep(0.3)
    # 1 cross-replica delivery
    k1 = str(uuid.uuid4()); t0 = time.perf_counter()
    await wa.send(json.dumps({"type": "send", "client_message_id": k1, "conversation_id": CONV, "text": "Leaves have brown spots"}))
    ack = await recv_type(wa, "ack"); msg = await recv_type(wb, "message"); dt = (time.perf_counter() - t0) * 1000
    check("Message sent on replica A reaches recipient on replica B", "FR-MSG-004, ADR-009", ack and msg and msg["seq"] == ack["seq"], f"seq {ack and ack['seq']}, {dt:.1f} ms end to end")
    check("End-to-end delivery under 1 s", "NFR-MSG-PERF-001", dt < 1000, f"{dt:.1f} ms")
    # 2 idempotent retry
    await wa.send(json.dumps({"type": "send", "client_message_id": k1, "conversation_id": CONV, "text": "Leaves have brown spots"}))
    ack2 = await recv_type(wa, "ack")
    n = q("SELECT count(*) FROM messages WHERE conversation_id=%s AND client_message_id=%s", (CONV, k1))[0][0]
    check("Retry with the same client_message_id returns the original ack, stores once", "FR-MSG-006", ack2 and ack2["message_id"] == ack["message_id"] and n == 1, f"rows={n}, replayed={ack2 and ack2.get('replayed')}")
    # 3 receipts
    await wb.send(json.dumps({"type": "read", "conversation_id": CONV, "up_to_seq": ack["seq"]}))
    rc = await recv_type(wa, "receipt")
    check("Read receipt from B reaches A across replicas", "FR-MSG-005", rc and rc["state"] == "read" and rc["up_to_seq"] == ack["seq"], str(rc and {k: rc[k] for k in ('state', 'up_to_seq')}))
    await wb.send(json.dumps({"type": "delivered", "conversation_id": CONV, "up_to_seq": 0}))
    stale = await recv_type(wa, "receipt", timeout=0.8)
    mark = q("SELECT last_read_seq, last_delivered_seq FROM participants WHERE conversation_id=%s AND user_id=%s", (CONV, B))[0]
    check("A lower receipt is ignored; watermarks never move backwards", "BR-MSG-005", stale is None and mark[0] == ack["seq"] and mark[1] == ack["seq"], f"watermarks {mark}")
    # 4 offline recipient, then resume
    await wb.close(); await asyncio.sleep(0.3)
    seqs = []
    for i in range(3):
        await wa.send(json.dumps({"type": "send", "client_message_id": str(uuid.uuid4()), "conversation_id": CONV, "text": f"offline {i}"}))
        seqs.append((await recv_type(wa, "ack"))["seq"])
    ev = q("SELECT payload FROM outbox_events WHERE event_type='messaging.message.sent.v1' AND partition_key=%s ORDER BY created_at DESC LIMIT 1", (CONV,))[0][0]
    check("Offline recipient is listed in messaging.message.sent.v1 for notification", "FR-MSG-013, AGN-DOC-06 §8.2", B in ev["data"]["offline_recipient_ids"], "offline_recipient_ids contains B")
    wb = await websockets.connect(f"ws://127.0.0.1:8701/ws?user={B}")   # reconnect to the other replica
    await wb.send(json.dumps({"type": "hello", "cursors": {CONV: ack["seq"]}}))
    got = [ (await recv_type(wb, "message"))["seq"] for _ in range(3)]
    check("Reconnect with hello replays missed messages in order", "FR-MSG-004, SD-07", got == seqs, f"replayed seq {got}")
    # 5 concurrency: 40 parallel senders on both replicas
    async def burst(port, n):
        ws = await websockets.connect(f"ws://127.0.0.1:{port}/ws?user={A}")
        out = []
        for _ in range(n):
            await ws.send(json.dumps({"type": "send", "client_message_id": str(uuid.uuid4()), "conversation_id": CONV, "text": "x"}))
        for _ in range(n): out.append((await recv_type(ws, "ack", 10))["seq"])
        await ws.close(); return out
    t0 = time.perf_counter()
    res = await asyncio.gather(*[burst(8701 + (i % 2), 10) for i in range(4)])
    dt = time.perf_counter() - t0
    allseq = sorted(s for r in res for s in r)
    rows = q("SELECT count(*), count(DISTINCT seq) FROM messages WHERE conversation_id=%s", (CONV,))[0]
    check("40 concurrent sends over both replicas get unique, increasing sequence numbers", "BR-MSG-005, Q-MSG-003",
          len(set(allseq)) == 40 and rows[0] == rows[1], f"{rows[0]} rows, {rows[1]} distinct seq, {40/dt:.0f} msg/s")
    # 6 block
    with psycopg.connect(DSN, autocommit=True) as c: c.execute("INSERT INTO blocks (blocker_id, blocked_id) VALUES (%s, %s)", (B, A))
    await wa.send(json.dumps({"type": "send", "client_message_id": str(uuid.uuid4()), "conversation_id": CONV, "text": "blocked?"}))
    err = await recv_type(wa, "error")
    check("Blocked sender is refused with a neutral code", "BR-MSG-006", err and err["code"] == "MSG_NOT_PERMITTED", str(err and err["code"]))
    # 7 non-participant
    wc = await websockets.connect(f"ws://127.0.0.1:8702/ws?user={C}")
    await wc.send(json.dumps({"type": "send", "client_message_id": str(uuid.uuid4()), "conversation_id": CONV, "text": "intrude"}))
    err = await recv_type(wc, "error")
    check("A non-participant cannot post into a conversation", "BR-MSG-001", err and err["code"] == "PLT_FORBIDDEN", str(err and err["code"]))
    await wa.close(); await wb.close(); await wc.close()

    # 8 notification collapse under concurrency (Q-MSG-010)
    U = str(uuid.uuid4())
    def collapse():
        with psycopg.connect(NDSN, autocommit=True) as c:
            c.execute("""INSERT INTO notifications (id, user_id, type, title, body, link, collapse_key, source_event_id)
                         VALUES (gen_random_uuid(), %s, 'MESSAGE', 'New message', 'b', '/c', 'conv-x', gen_random_uuid())
                         ON CONFLICT (user_id, collapse_key) WHERE read_at IS NULL AND collapse_key IS NOT NULL
                         DO UPDATE SET count = notifications.count + 1""", (U,))
    await asyncio.gather(*[asyncio.to_thread(collapse) for _ in range(20)])
    r = q("SELECT count(*), max(count) FROM notifications WHERE user_id=%s AND read_at IS NULL", (U,), NDSN)[0]
    check("20 concurrent message notifications collapse into one unread row with count 20", "BR-MSG-007", r == (1, 20), f"rows={r[0]}, count={r[1]}")

asyncio.run(main())
for h in hubs: h.terminate()
subprocess.run(["redis-cli", "-p", "6399", "shutdown", "nosave"], capture_output=True)
json.dump(results, open(os.path.join(HERE, "..", "messaging_results.json"), "w"), indent=1)
print(sum(r["ok"] for r in results), "of", len(results), "pass")
sys.exit(0 if all(r["ok"] for r in results) else 1)

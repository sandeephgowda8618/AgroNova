"""Prototype of the messaging-service WebSocket hub (AGN-DOC-12). Not production code.
Implements AGN-DOC-06 §6.2 frames with AGN-DOC-10 queries Q-MSG-002/003/005/007/008 and Redis pub/sub (ADR-009).
Usage: python3 hub.py <port> <replica_id>"""
import asyncio, json, sys, uuid
from urllib.parse import urlparse, parse_qs
import psycopg, redis.asyncio as aioredis, websockets

PORT, REPLICA = int(sys.argv[1]), sys.argv[2]
DSN = "host=/tmp port=5499 user=postgres dbname=agn_messaging"
R = aioredis.Redis(port=6399)
local = {}          # user_id -> set(websocket)


async def db():
    return await psycopg.AsyncConnection.connect(DSN, autocommit=False)


async def send(ws, frame):
    try: await ws.send(json.dumps(frame, default=str))
    except websockets.ConnectionClosed: pass


async def to_user(uid, frame):
    for ws in list(local.get(uid, ())): await send(ws, frame)


async def participants(conn, conv):
    cur = await conn.execute("SELECT user_id::text FROM participants WHERE conversation_id = %s AND left_at IS NULL", (conv,))
    return [r[0] for r in await cur.fetchall()]


async def handle_send(ws, uid, f):
    conv, cmid = f["conversation_id"], f["client_message_id"]
    async with await db() as conn:
        members = await participants(conn, conv)
        if uid not in members:
            return await send(ws, {"type": "error", "code": "PLT_FORBIDDEN", "client_message_id": cmid})
        others = [m for m in members if m != uid]
        cur = await conn.execute(   # BR-MSG-006 via local data (Q-MSG-008)
            "SELECT 1 FROM blocks WHERE blocker_id = ANY(%s::uuid[]) AND blocked_id = %s", (others, uid))
        if await cur.fetchone():
            return await send(ws, {"type": "error", "code": "MSG_NOT_PERMITTED", "client_message_id": cmid})
        cur = await conn.execute(   # Q-MSG-002 idempotent retry
            "SELECT id::text, seq FROM messages WHERE conversation_id = %s AND sender_id = %s AND client_message_id = %s", (conv, uid, cmid))
        row = await cur.fetchone()
        if row:
            return await send(ws, {"type": "ack", "client_message_id": cmid, "message_id": row[0], "seq": row[1], "replayed": True})
        cur = await conn.execute("""
            WITH c AS (UPDATE conversations SET last_seq = last_seq + 1, last_message_at = now() WHERE id = %(c)s RETURNING last_seq),
                 m AS (INSERT INTO messages (id, conversation_id, seq, sender_id, client_message_id, type, text)
                       SELECT gen_random_uuid(), %(c)s, c.last_seq, %(u)s, %(k)s, 'TEXT', %(t)s FROM c
                       ON CONFLICT (conversation_id, sender_id, client_message_id) DO NOTHING RETURNING id, seq, sent_at),
                 s AS (UPDATE participants SET last_read_seq = greatest(last_read_seq, (SELECT seq FROM m)),
                                               last_delivered_seq = greatest(last_delivered_seq, (SELECT seq FROM m))
                       WHERE conversation_id = %(c)s AND user_id = %(u)s AND EXISTS (SELECT 1 FROM m))
            SELECT id::text, seq, sent_at FROM m""", dict(c=conv, u=uid, k=cmid, t=f.get("text", "")))
        row = await cur.fetchone()
        if row is None:     # lost a race with an identical retry: return the stored one
            await conn.rollback()
            cur = await conn.execute("SELECT id::text, seq, sent_at FROM messages WHERE conversation_id=%s AND sender_id=%s AND client_message_id=%s", (conv, uid, cmid))
            row = await cur.fetchone()
            return await send(ws, {"type": "ack", "client_message_id": cmid, "message_id": row[0], "seq": row[1], "replayed": True})
        mid, seq, sent_at = row
        online = [o for o in others if await R.exists(f"agn:messaging:presence:{o}")]
        offline = [o for o in others if o not in online]
        env = {"specversion": "1.0", "id": str(uuid.uuid4()), "type": "messaging.message.sent.v1", "source": "/services/messaging-service",
               "subject": conv, "data": {"message_id": mid, "conversation_id": conv, "seq": seq, "sender_id": uid, "type": "text",
                                         "recipient_ids": others, "offline_recipient_ids": offline}}
        await conn.execute("INSERT INTO outbox_events (id, event_type, partition_key, payload) VALUES (%s, %s, %s, %s)",
                           (env["id"], env["type"], conv, json.dumps(env)))
        await conn.commit()
    await send(ws, {"type": "ack", "client_message_id": cmid, "message_id": mid, "seq": seq, "sent_at": sent_at})
    await R.publish(f"agn:messaging:conv:{conv}", json.dumps({"type": "message", "message_id": mid, "conversation_id": conv, "seq": seq,
                                                              "sender_id": uid, "message_type": "text", "content": f.get("text", ""),
                                                              "sent_at": str(sent_at), "_to": others}))


async def handle_receipt(uid, f, state):
    async with await db() as conn:    # Q-MSG-007 forward-only watermarks
        if state == "read":
            cur = await conn.execute("""UPDATE participants SET last_read_seq = greatest(last_read_seq, %s), last_delivered_seq = greatest(last_delivered_seq, %s)
                                     WHERE conversation_id = %s AND user_id = %s RETURNING last_read_seq""", (f["up_to_seq"], f["up_to_seq"], f["conversation_id"], uid))
        else:
            cur = await conn.execute("""UPDATE participants SET last_delivered_seq = greatest(last_delivered_seq, %s)
                                     WHERE conversation_id = %s AND user_id = %s RETURNING last_delivered_seq""", (f["up_to_seq"], f["conversation_id"], uid))
        mark = (await cur.fetchone())[0]
        members = await participants(conn, f["conversation_id"])
        await conn.commit()
    if mark == f["up_to_seq"]:   # only forward moves are broadcast (BR-MSG-005)
        await R.publish(f"agn:messaging:conv:{f['conversation_id']}", json.dumps(
            {"type": "receipt", "conversation_id": f["conversation_id"], "user_id": uid, "state": state, "up_to_seq": mark,
             "_to": [m for m in members if m != uid]}))


async def handle_hello(ws, uid, f):
    async with await db() as conn:    # Q-MSG-005 resume
        for conv, last in f.get("cursors", {}).items():
            cur = await conn.execute("SELECT id::text, seq, sender_id::text, text, sent_at FROM messages WHERE conversation_id = %s AND seq > %s ORDER BY seq LIMIT 500", (conv, last))
            for mid, seq, sender, text, sent_at in await cur.fetchall():
                await send(ws, {"type": "message", "message_id": mid, "conversation_id": conv, "seq": seq, "sender_id": sender,
                                "message_type": "text", "content": text, "sent_at": sent_at, "resumed": True})


async def session(ws):
    uid = parse_qs(urlparse(ws.request.path).query)["user"][0]   # prototype: JWT in production
    local.setdefault(uid, set()).add(ws)
    await R.set(f"agn:messaging:presence:{uid}", REPLICA, ex=60)
    try:
        async for raw in ws:
            f = json.loads(raw)
            t = f.get("type")
            if t == "send": await handle_send(ws, uid, f)
            elif t in ("delivered", "read"): await handle_receipt(uid, f, t)
            elif t == "hello": await handle_hello(ws, uid, f)
            elif t == "ping": await send(ws, {"type": "pong"})
    finally:
        local[uid].discard(ws)
        if not local[uid]: await R.delete(f"agn:messaging:presence:{uid}")


async def fanout():
    ps = R.pubsub()
    await ps.psubscribe("agn:messaging:conv:*", "agn:messaging:user:*")
    async for m in ps.listen():
        if m["type"] != "pmessage": continue
        frame = json.loads(m["data"]); to = frame.pop("_to", [])
        for uid in to:
            if uid in local: await to_user(uid, frame)


async def main():
    asyncio.create_task(fanout())
    async with websockets.serve(session, "127.0.0.1", PORT):
        print(f"hub {REPLICA} on {PORT}", flush=True)
        await asyncio.Future()

asyncio.run(main())

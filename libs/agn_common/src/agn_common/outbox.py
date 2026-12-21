"""Transactional outbox and relay (AGN-DOC-11 §10, AGN-DOC-18).

Services never call Kafka inside a request: they insert an outbox row in the same transaction as the domain change.
One relay per database is active (pg_try_advisory_lock); it publishes PENDING rows in seq order and marks them.
"""
import asyncio
import json
import uuid
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession

from agn_common import telemetry
from agn_common.events import make_envelope, validate_payload
from agn_common.logging import get_logger

log = get_logger(__name__)
RELAY_LOCK_KEY = 0x41474E4F  # "AGNO": one advisory lock id per database
BATCH = 100


async def add_event(session: AsyncSession, event_type: str, source_service: str, key: str, data: dict[str, Any]) -> str:
    """Validate and queue an event inside the caller's open transaction. Returns the CloudEvents id."""
    validate_payload(event_type, data)
    env = make_envelope(event_type, source_service, key, data, traceparent=telemetry.traceparent())
    await session.execute(
        text("INSERT INTO outbox_events (id, event_type, partition_key, payload) "
             "VALUES (:id, :t, :k, CAST(:p AS jsonb))"),
        {"id": uuid.UUID(env["id"]), "t": event_type, "k": str(key), "p": json.dumps(env)},
    )
    await session.execute(text("SELECT pg_notify('outbox', :t)"), {"t": event_type})
    return env["id"]


class Publisher(Protocol):
    # keyword-only, as aiokafka's fourth positional parameter is `partition`, not headers
    async def send_and_wait(self, topic: str, value: bytes, *, key: bytes, headers: list[tuple[str, bytes]]) -> Any: ...


async def relay_once(conn: AsyncConnection, publisher: Publisher) -> int:
    """Claim up to 100 PENDING rows (Q-PLT-001), publish in seq order, then mark PUBLISHED. Returns rows published."""
    async with conn.begin():
        rows = (await conn.execute(text(
            "SELECT id, event_type, partition_key, payload FROM outbox_events "
            "WHERE status = 'PENDING' ORDER BY seq LIMIT :n FOR UPDATE SKIP LOCKED"), {"n": BATCH})).all()
        for row in rows:
            env = row.payload if isinstance(row.payload, dict) else json.loads(row.payload)
            headers = [("ce_type", row.event_type.encode()), ("ce_id", str(row.id).encode())]
            for h in ("traceparent", "correlationid"):
                if env.get(h):
                    headers.append((h, env[h].encode()))
            await publisher.send_and_wait(row.event_type, json.dumps(env).encode(), key=row.partition_key.encode(),
                                          headers=headers)
        if rows:
            await conn.execute(text(
                "UPDATE outbox_events SET status = 'PUBLISHED', published_at = now() WHERE id = ANY(:ids)"),
                {"ids": [r.id for r in rows]})
    return len(rows)


async def run_relay(engine: AsyncEngine, publisher: Publisher, stop: asyncio.Event, poll_s: float = 0.2) -> None:
    """Loop forever: hold the advisory lock (lose it on crash, taken over within ~1 s), publish, sleep."""
    while not stop.is_set():
        try:
            async with engine.connect() as conn:
                got = (await conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": RELAY_LOCK_KEY})).scalar()
                await conn.commit()
                if not got:
                    await _sleep(stop, 1.0)
                    continue
                log.info("outbox_relay_active")
                while not stop.is_set():
                    n = await relay_once(conn, publisher)
                    if n < BATCH:
                        await _sleep(stop, poll_s)
        except Exception as exc:  # broker or DB down: retry; rows stay PENDING
            log.warning("outbox_relay_error", error=repr(exc))
            await _sleep(stop, 1.0)


async def _sleep(stop: asyncio.Event, seconds: float) -> None:
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass

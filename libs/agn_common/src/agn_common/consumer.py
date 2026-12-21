"""Idempotent Kafka consumer with retries and dead-letter topics (AGN-DOC-11 §11).

for record: in one DB transaction insert processed_events(ce_id) if absent, apply the effect; then commit the offset.
Transient errors retry with 1 s, 5 s, 30 s backoff; after that, or on a permanent error, the record goes to <topic>.dlt.
"""
import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from agn_common import metrics, telemetry
from agn_common.events import SchemaError, validate_payload
from agn_common.logging import get_logger, request_id_var

log = get_logger(__name__)
BACKOFF_S = (1.0, 5.0, 30.0)
Handler = Callable[[AsyncSession, dict[str, Any]], Awaitable[None]]


class PermanentError(Exception):
    """The record can never succeed (bad payload, unknown version): dead-letter immediately."""


async def process_envelope(
    maker: async_sessionmaker[AsyncSession], envelope: dict[str, Any], handler: Handler,
) -> bool:
    """Apply one event exactly once. Returns False if it was a duplicate delivery."""
    try:
        validate_payload(envelope["type"], envelope["data"])
    except (SchemaError, KeyError) as exc:
        raise PermanentError(str(exc)) from exc
    token = request_id_var.set(envelope.get("correlationid"))
    sp_cm = telemetry.span(f"kafka consume {envelope['type']}", telemetry.SpanKind.CONSUMER,
                           carrier={"traceparent": envelope["traceparent"]} if envelope.get("traceparent") else {},
                           attributes={"messaging.system": "kafka", "messaging.destination.name": envelope["type"],
                                       "messaging.message.id": envelope["id"]})
    try:
        with sp_cm:
            return await _apply(maker, envelope, handler)
    finally:
        request_id_var.reset(token)


async def _apply(maker: async_sessionmaker[AsyncSession], envelope: dict[str, Any], handler: Handler) -> bool:
    async with maker() as session, session.begin():
        inserted = (await session.execute(text(
            "INSERT INTO processed_events (event_id, event_type, status, attempts, processed_at) "
            "VALUES (:id, :t, 'PROCESSED', 1, now()) ON CONFLICT (event_id) DO NOTHING RETURNING event_id"),
            {"id": uuid.UUID(envelope["id"]), "t": envelope["type"]})).first()
        if inserted is None:
            return False
        await handler(session, envelope)
    return True


class EventConsumer:
    """Runs one consumer group over a set of topics, dispatching each event type to its handler."""

    def __init__(self, *, bootstrap: str, group_id: str, handlers: dict[str, Handler],
                 maker: async_sessionmaker[AsyncSession], backoff_s: tuple[float, ...] = BACKOFF_S) -> None:
        self.bootstrap, self.group_id, self.handlers, self.maker, self.backoff_s = (
            bootstrap, group_id, handlers, maker, backoff_s)

    async def run(self, stop: asyncio.Event) -> None:
        from aiokafka import AIOKafkaConsumer, AIOKafkaProducer

        consumer = AIOKafkaConsumer(*self.handlers, bootstrap_servers=self.bootstrap, group_id=self.group_id,
                                    enable_auto_commit=False, auto_offset_reset="earliest", max_poll_records=100)
        dlt = AIOKafkaProducer(bootstrap_servers=self.bootstrap, enable_idempotence=True)
        await consumer.start()
        await dlt.start()
        try:
            while not stop.is_set():
                batches = await consumer.getmany(timeout_ms=500)
                for tp, records in batches.items():
                    for rec in records:
                        await self._handle(rec, dlt)
                        await consumer.commit({tp: rec.offset + 1})
        finally:
            await consumer.stop()
            await dlt.stop()

    async def _handle(self, rec, dlt) -> None:
        if rec.timestamp:  # how far behind the group is: age of the record it is taking now (§9.2, NFR-PLT-OBS-005)
            metrics.CONSUMER_LAG.labels(self.group_id, rec.topic).set(max(0.0, time.time() - rec.timestamp / 1000))
        start = time.perf_counter()
        outcome = await self._process(rec, dlt)
        metrics.CONSUMER_RECORDS.labels(self.group_id, rec.topic, outcome).inc()
        metrics.CONSUMER_LATENCY.labels(self.group_id, rec.topic).observe(time.perf_counter() - start)

    async def _process(self, rec, dlt) -> str:
        """Returns the outcome: processed, duplicate or dead_lettered."""
        reason = ""
        try:
            envelope = json.loads(rec.value)
            handler = self.handlers[rec.topic]
        except (ValueError, KeyError) as exc:
            await self._dead_letter(rec, dlt, f"undecodable: {exc!r}")
            return "dead_lettered"
        for attempt in range(len(self.backoff_s) + 1):
            try:
                return "processed" if await process_envelope(self.maker, envelope, handler) else "duplicate"
            except PermanentError as exc:
                reason = f"permanent: {exc}"
                break
            except Exception as exc:  # transient: retry with backoff
                reason = f"transient after {attempt + 1} attempts: {exc!r}"
                if attempt < len(self.backoff_s):
                    log.warning("consumer_retry", topic=rec.topic, attempt=attempt + 1, error=repr(exc))
                    await asyncio.sleep(self.backoff_s[attempt])
        await self._dead_letter(rec, dlt, reason)
        return "dead_lettered"

    async def _dead_letter(self, rec, dlt, reason: str) -> None:
        log.error("consumer_dead_letter", topic=rec.topic, offset=rec.offset, reason=reason)
        headers = list(rec.headers or []) + [
            ("x-original-topic", rec.topic.encode()), ("x-original-partition", str(rec.partition).encode()),
            ("x-original-offset", str(rec.offset).encode()), ("x-consumer-group", self.group_id.encode()),
            ("x-error", reason[:500].encode()),
        ]
        await dlt.send_and_wait(f"{rec.topic}.dlt", rec.value, key=rec.key, headers=headers)
        metrics.DLT_RECORDS.labels(rec.topic).inc()

"""SVC-14 notification-service entry point (REST 8114)."""
import asyncio
from datetime import UTC, datetime

from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.logging import get_logger
from agn_common.scheduler import LeaderLock
from fastapi import FastAPI

from app.api import router
from app.service import NotificationService
from app.settings import NotificationSettings

log = get_logger(__name__)


def ts(value: str | None) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else datetime.now(UTC)


async def startup(app: FastAPI) -> None:
    app.state.notifications = NotificationService(app.state.settings, app.state.redis)


def handlers(n: NotificationService):
    async def profile(session, env):
        d = env["data"]
        await n.upsert_language(session, d["user_id"], d["language"], d["profile_version"], ts(env.get("time")))

    async def deleted(session, env):
        await n.on_user_deleted(session, env["data"]["user_id"])

    return {
        "identity.verification.decided.v1": n.on_verification, "identity.user.deleted.v1": deleted,
        "profile.profile.updated.v1": profile, "disease.diagnosis.completed.v1": n.on_diagnosis,
        "market.alert.triggered.v1": n.on_alert, "community.comment.created.v1": n.on_comment,
        "community.answer.verified.v1": n.on_verified, "community.content.moderated.v1": n.on_moderated,
        "dealer.review.created.v1": n.on_review, "messaging.message.sent.v1": n.on_message,
    }


# AGN-DOC-11 §8: one consumer group per producer domain (notification-service.<domain>).
GROUPS = {
    "identity": {"identity.verification.decided.v1", "identity.user.deleted.v1"},
    "profile": {"profile.profile.updated.v1"},
    "disease": {"disease.diagnosis.completed.v1"},
    "market": {"market.alert.triggered.v1"},
    "community": {"community.comment.created.v1", "community.answer.verified.v1", "community.content.moderated.v1"},
    "dealer": {"dealer.review.created.v1"},
    "messaging": {"messaging.message.sent.v1"},
}


async def consumers_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: NotificationSettings = app.state.settings
    if not s.kafka_enabled:
        return
    all_handlers = handlers(app.state.notifications)

    async def run(domain: str, topics: set[str]) -> None:
        consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id=f"notification-service.{domain}",
                                 handlers={t: all_handlers[t] for t in topics}, maker=app.state.sessionmaker)
        while not stop.is_set():
            try:
                await consumer.run(stop)
            except Exception as exc:
                log.warning("consumer_restart", group=domain, error=repr(exc))
                await asyncio.sleep(2)

    await asyncio.gather(*(run(d, t) for d, t in GROUPS.items()))


async def retention_job(app: FastAPI, stop: asyncio.Event) -> None:
    """BR-MSG-007: notifications are kept 90 days."""
    lock = LeaderLock(app.state.redis_rl, "notification", "retention", ttl_ms=600_000)
    while not stop.is_set():
        try:
            if await lock.acquire():
                try:
                    async with app.state.sessionmaker() as session, session.begin():
                        await app.state.notifications.purge(session)
                finally:
                    await lock.release()
        except Exception as exc:
            log.warning("retention_failed", error=repr(exc))
        try:
            await asyncio.wait_for(stop.wait(), timeout=24 * 3600)
        except TimeoutError:
            pass


def build(settings: NotificationSettings | None = None) -> FastAPI:
    return create_app(settings or NotificationSettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, consumers_job, retention_job])


app = build()

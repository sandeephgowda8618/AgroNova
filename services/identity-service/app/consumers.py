"""Kafka consumers of identity-service (AGN-DOC-11 §8): platform.audit.recorded.v1 from every service and
community.content.moderated.v1 (BR-COM-006 sanctions)."""
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.service import IdentityService


def audit_handler(identity: IdentityService):
    async def handle(session: AsyncSession, envelope: dict) -> None:
        d = envelope["data"]
        role = d.get("actor_role")
        await identity.audit(
            session, actor_id=uuid.UUID(d["actor_id"]) if d.get("actor_id") else None,
            actor_role=role if role in ("farmer", "expert", "dealer", "moderator", "admin") else None,
            action=d["action"], target_type=d["target_type"], target_id=d["target_id"], outcome=d["outcome"],
            reason=d.get("reason"), source_service=envelope["source"].rsplit("/", 1)[-1],
            occurred_at=datetime.fromisoformat(d["occurred_at"].replace("Z", "+00:00")),
            event_id=uuid.UUID(envelope["id"]))
    return handle


SANCTION_DURATION = {"suspend_24h": timedelta(hours=24), "suspend_7d": timedelta(days=7)}


def moderation_handler(identity: IdentityService):
    """BR-COM-006: a 24-hour or 7-day sanction suspends posting and messaging (not sign-in). identity-service records
    it and publishes identity.user.suspended.v1 with `until` so messaging-service enforces it (RC-007).
    Escalations stay with an Administrator, who uses API-02 suspension for a permanent suspension."""
    async def handle(session: AsyncSession, envelope: dict) -> None:
        d = envelope["data"]
        sanction = d.get("sanction")
        occurred = datetime.fromisoformat(envelope["time"].replace("Z", "+00:00")) if envelope.get("time") \
            else datetime.now(UTC)
        await identity.audit(session, actor_id=uuid.UUID(d["moderator_id"]), actor_role="moderator",
                             action=f"community.{d['action']}" + (f".{sanction}" if sanction else ""),
                             target_type="user", target_id=d["author_id"], reason=d.get("reason"),
                             source_service="community-service", occurred_at=occurred,
                             event_id=uuid.UUID(envelope["id"]))
        if sanction in SANCTION_DURATION:
            await identity.posting_suspension(session, d["author_id"], occurred + SANCTION_DURATION[sanction],
                                              d.get("reason") or sanction)
    return handle

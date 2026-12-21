"""Kafka consumers of identity-service (AGN-DOC-11 §8): platform.audit.recorded.v1 from every service."""
import uuid
from datetime import datetime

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

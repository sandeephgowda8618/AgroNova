"""SVC-12 dealer-service entry point (REST 8112)."""
import asyncio
from datetime import UTC, datetime

from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.grpc import ServiceClient, ServiceIdentity
from agn_common.logging import get_logger
from fastapi import FastAPI

from app.api import router
from app.service import DealerService
from app.settings import DealerSettings

log = get_logger(__name__)


def ts(value: str | None) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else datetime.now(UTC)


def make_reply_checker(app: FastAPI):
    """messaging-service HasDealerReplied (call table: 0.5 s, 2 retries) for BR-DLR-003."""
    s: DealerSettings = app.state.settings
    client: ServiceClient | None = None

    async def check(farmer_id: str, dealer_user_id: str) -> bool:
        nonlocal client
        from agn_proto.agronova.messaging.v1 import messaging_pb2 as pb
        from agn_proto.agronova.messaging.v1 import messaging_pb2_grpc as pbg

        if client is None:
            identity = getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)
            client = ServiceClient(identity, "messaging-service", s.messaging_grpc_target, pbg.MessagingStub)
        resp = await client.call("HasDealerReplied", pb.HasDealerRepliedRequest(farmer_id=farmer_id,
                                                                                dealer_id=dealer_user_id))
        return resp.replied

    return check


async def startup(app: FastAPI) -> None:
    checker = getattr(app.state, "reply_checker", None) or make_reply_checker(app)
    app.state.dealers = DealerService(app.state.settings, checker)


def handlers(dealers: DealerService):
    async def roles(session, env):
        await dealers.on_roles(session, env["data"], ts(env.get("time")))

    async def decided(session, env):
        await dealers.on_verification(session, env["data"], ts(env.get("time")))

    async def deleted(session, env):
        await dealers.on_user_deleted(session, env["data"]["user_id"])

    return {"identity.role.changed.v1": roles, "identity.verification.decided.v1": decided,
            "identity.user.deleted.v1": deleted}


async def consumer_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: DealerSettings = app.state.settings
    if not s.kafka_enabled:
        return
    consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id="dealer-service.identity",
                             handlers=handlers(app.state.dealers), maker=app.state.sessionmaker)
    while not stop.is_set():
        try:
            await consumer.run(stop)
        except Exception as exc:
            log.warning("consumer_restart", error=repr(exc))
            await asyncio.sleep(2)


def build(settings: DealerSettings | None = None) -> FastAPI:
    return create_app(settings or DealerSettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, consumer_job])


app = build()

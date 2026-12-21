"""SVC-02 identity-service entry point."""
import asyncio

from agn_common.app import create_app, outbox_relay_job
from agn_common.auth import JwksCache, TokenVerifier
from agn_common.consumer import EventConsumer
from agn_common.logging import get_logger
from agn_common.scheduler import LeaderLock
from fastapi import FastAPI

from app.api import router
from app.consumers import audit_handler, moderation_handler
from app.keys import KeyRing
from app.mailer import Mailer
from app.service import IdentityService
from app.settings import IdentitySettings

log = get_logger(__name__)


async def startup(app: FastAPI) -> None:
    s: IdentitySettings = app.state.settings
    if not hasattr(app.state, "keys"):
        app.state.keys = KeyRing.load(s.signing_key_dir, generate_if_empty=s.generate_dev_keys)
    cache = JwksCache()
    cache.set_keys(app.state.keys.jwks())  # identity verifies its own tokens without an HTTP round trip
    app.state.token_verifier = TokenVerifier(cache, s.jwt_issuer, s.jwt_audience, s.jwt_leeway_s,
                                             redis=app.state.redis_rl)
    app.state.identity = IdentityService(s, app.state.keys, app.state.redis_rl)
    if not hasattr(app.state, "mailer"):
        app.state.mailer = Mailer(s.smtp_host, s.smtp_port, s.mail_from)
    if s.bootstrap_admin_email and s.bootstrap_admin_password:
        async with app.state.sessionmaker() as session, session.begin():
            await app.state.identity.ensure_admin(session, s.bootstrap_admin_email, s.bootstrap_admin_password)


async def anonymiser_job(app: FastAPI, stop: asyncio.Event) -> None:
    """BR-IDN-007: hourly, under the scheduler leader lock (ADR-013)."""
    lock = LeaderLock(app.state.redis_rl, "identity", "anonymise-deleted")
    while not stop.is_set():
        try:
            if await lock.acquire():
                try:
                    async with app.state.sessionmaker() as session, session.begin():
                        n = await app.state.identity.anonymise_deleted(session)
                    if n:
                        log.info("accounts_anonymised", count=n)
                finally:
                    await lock.release()
        except Exception as exc:
            log.warning("anonymiser_failed", error=repr(exc))
        try:
            await asyncio.wait_for(stop.wait(), timeout=3600)
        except TimeoutError:
            pass


async def audit_consumer_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: IdentitySettings = app.state.settings
    if not s.kafka_enabled:
        return
    consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id="identity-service.platform",
                             handlers={"platform.audit.recorded.v1": audit_handler(app.state.identity),
                                       "community.content.moderated.v1": moderation_handler(app.state.identity)},
                             maker=app.state.sessionmaker)
    while not stop.is_set():
        try:
            await consumer.run(stop)
        except Exception as exc:
            log.warning("audit_consumer_restart", error=repr(exc))
            await asyncio.sleep(2)


def build(settings: IdentitySettings | None = None) -> FastAPI:
    return create_app(settings or IdentitySettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, anonymiser_job, audit_consumer_job])


app = build()

"""SVC-08 disease-service entry point (REST 8108, gRPC 9108, diagnosis worker)."""
import asyncio

from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server
from agn_common.logging import get_logger
from agn_common.scheduler import LeaderLock
from agn_proto.agronova.disease.v1 import disease_pb2_grpc as pbg
from fastapi import FastAPI

from app.api import router
from app.grpc_api import DiseaseServicer
from app.service import DiseaseService, Models
from app.settings import DiseaseSettings

log = get_logger(__name__)


def _identity(app: FastAPI):
    s: DiseaseSettings = app.state.settings
    return getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)


def clients(app: FastAPI):
    """media GetObject, knowledge Search, speech Translate/Synthesize (call table: RC-004)."""
    s: DiseaseSettings = app.state.settings
    made: dict[str, ServiceClient] = {}

    def client(callee: str, target: str, stub):
        if callee not in made:
            made[callee] = ServiceClient(_identity(app), callee, target, stub)
        return made[callee]

    async def get_image(media_id: str) -> bytes:
        from agn_proto.agronova.media.v1 import media_pb2 as mp
        from agn_proto.agronova.media.v1 import media_pb2_grpc as mpg
        c = client("media-service", s.media_grpc_target, mpg.MediaStub)
        return b"".join([x.data async for x in c.stream("GetObject", mp.GetObjectRequest(media_id=media_id))])

    async def search(query: str, disease_code: str | None, crop_ids: list[str] | None, top_k: int) -> list[dict]:
        from agn_proto.agronova.knowledge.v1 import knowledge_pb2 as kp
        from agn_proto.agronova.knowledge.v1 import knowledge_pb2_grpc as kpg
        c = client("knowledge-service", s.knowledge_grpc_target, kpg.KnowledgeStub)
        r = await c.call("Search", kp.SearchRequest(query=query, language="en", top_k=top_k, filters=kp.SearchFilters(
            disease_code=disease_code or "", crop_ids=crop_ids or [])))
        return [{"chunk_id": p.chunk_id, "document_id": p.document_id, "text": p.text, "title": p.title,
                 "publisher": p.publisher, "section": p.section, "language": p.language,
                 "rerank_score": round(p.rerank_score, 4)} for p in r.passages]

    async def translate(text_: str, source: str, target: str) -> str:
        from agn_proto.agronova.speech.v1 import speech_pb2 as sp
        from agn_proto.agronova.speech.v1 import speech_pb2_grpc as spg
        c = client("speech-language-service", s.speech_grpc_target, spg.SpeechStub)
        r = await c.call("Translate", sp.TranslateRequest(text=text_, source_language=source, target_language=target,
                                                          use_glossary=True))
        return r.text

    async def synthesize(text_: str, language: str, part: int = 0) -> dict:
        from agn_proto.agronova.speech.v1 import speech_pb2 as sp
        from agn_proto.agronova.speech.v1 import speech_pb2_grpc as spg
        c = client("speech-language-service", s.speech_grpc_target, spg.SpeechStub)
        r = await c.call("Synthesize", sp.SynthesizeRequest(text=text_, language=language, part=part))
        return {"media_id": r.media_id, "duration_s": round(r.duration_s, 2), "model_version": r.model_version,
                "part": r.part, "parts": r.parts, "text": r.text, "audio_url": r.audio_url}

    return get_image, search, translate, synthesize


async def startup(app: FastAPI) -> None:
    s: DiseaseSettings = app.state.settings
    if not hasattr(app.state, "disease"):
        get_image, search, translate, synthesize = clients(app)
        app.state.disease = DiseaseService(s, Models(s), app.state.redis, get_image=get_image, search=search,
                                           translate=translate, synthesize=synthesize)
    d: DiseaseService = app.state.disease
    async with app.state.sessionmaker() as session, session.begin():
        await d.sync_versions(session)
    async with app.state.sessionmaker() as session:
        await d.refresh_model(session)
    await asyncio.to_thread(d.models.gate)

    async def ready() -> bool:
        return d.models.classifier is not None or s.environment in ("test", "local")
    app.state.ready_checks = {"classifier": ready}


async def consumers_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: DiseaseSettings = app.state.settings
    if not s.kafka_enabled:
        return
    d: DiseaseService = app.state.disease

    async def requested(session, env):
        await d.process(session, env["data"]["diagnosis_id"], notify=True)

    async def promoted(session, env):  # every instance reloads (its own consumer group)
        await d.refresh_model(session)

    async def deleted(session, env):
        await d.on_user_deleted(session, env["data"]["user_id"])

    groups = [("disease-service.worker", {"disease.diagnosis.requested.v1": requested}),
              (f"disease-service.reload.{s.replica_id}", {"disease.model.promoted.v1": promoted}),
              ("disease-service.identity", {"identity.user.deleted.v1": deleted})]

    async def run(group: str, handlers: dict) -> None:
        consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id=group, handlers=handlers,
                                 maker=app.state.sessionmaker)
        while not stop.is_set():
            try:
                await consumer.run(stop)
            except Exception as exc:
                log.warning("consumer_restart", group=group, error=repr(exc))
                await asyncio.sleep(2)

    await asyncio.gather(*(run(g, h) for g, h in groups))


async def recovery_job(app: FastAPI, stop: asyncio.Event) -> None:
    """Q-DIS-002: diagnoses stuck in QUEUED or PROCESSING for 5 minutes are processed again (one replica)."""
    lock = LeaderLock(app.state.redis_rl, "disease", "recovery", ttl_ms=120_000)
    d: DiseaseService = app.state.disease
    while not stop.is_set():
        try:
            if await lock.acquire():
                try:
                    async with app.state.sessionmaker() as session, session.begin():
                        stuck = await d.recover(session)
                    for did in stuck:
                        async with app.state.sessionmaker() as session, session.begin():
                            await d.process(session, did, notify=True)
                finally:
                    await lock.release()
        except Exception as exc:
            log.warning("recovery_failed", error=repr(exc))
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
        except TimeoutError:
            pass


async def guidance_warm_job(app: FastAPI, stop: asyncio.Event) -> None:
    """RC-041: once the stack has settled, then daily, every class's guidance in every language (one replica)."""
    s: DiseaseSettings = app.state.settings
    if not s.guidance_warm:
        return
    delay = 180.0
    while True:
        try:
            await asyncio.wait_for(stop.wait(), timeout=delay)
            return
        except TimeoutError:
            pass
        delay = 24 * 3600.0
        lock = LeaderLock(app.state.redis_rl, "disease", "guidance-warm", ttl_ms=3_600_000)
        if not await lock.acquire():
            continue
        try:
            n = await app.state.disease.warm_guidance(app.state.sessionmaker)
            log.info("guidance_warmed", entries=n)
        except Exception as exc:
            log.warning("guidance_warm_failed", error=repr(exc))
        finally:
            await lock.release()


async def grpc_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: DiseaseSettings = app.state.settings
    if not s.grpc_port:
        return
    server = grpc_server(_identity(app))
    pbg.add_DiseaseServicer_to_server(DiseaseServicer(app), server)
    server.add_insecure_port(f"0.0.0.0:{s.grpc_port}")
    await server.start()
    await stop.wait()
    await server.stop(5)


def build(settings: DiseaseSettings | None = None) -> FastAPI:
    return create_app(settings or DiseaseSettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, consumers_job, recovery_job, guidance_warm_job, grpc_job])


app = build()

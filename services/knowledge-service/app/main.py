"""SVC-05 knowledge-service entry point (REST 8105, gRPC 9105, ingestion worker)."""
import asyncio

from agn_common.app import create_app, outbox_relay_job
from agn_common.consumer import EventConsumer
from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server
from agn_common.logging import get_logger
from agn_common.scheduler import LeaderLock
from agn_proto.agronova.knowledge.v1 import knowledge_pb2_grpc as pbg
from fastapi import FastAPI

from app import models
from app.api import router
from app.grpc_api import KnowledgeServicer
from app.service import KnowledgeService
from app.settings import KnowledgeSettings

log = get_logger(__name__)


def _identity(app: FastAPI):
    s: KnowledgeSettings = app.state.settings
    return getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)


def media_fetcher(app: FastAPI):
    """media-service GetObject (call table: 5 s, 3 retries), streamed and joined."""
    s: KnowledgeSettings = app.state.settings
    client: ServiceClient | None = None

    async def fetch(media_id: str) -> tuple[bytes, str]:
        nonlocal client
        from agn_proto.agronova.media.v1 import media_pb2 as mp
        from agn_proto.agronova.media.v1 import media_pb2_grpc as mpg
        if client is None:
            client = ServiceClient(_identity(app), "media-service", s.media_grpc_target, mpg.MediaStub)
        parts, content_type = [], "application/octet-stream"
        async for chunk in client.stream("GetObject", mp.GetObjectRequest(media_id=media_id)):
            if chunk.content_type:
                content_type = chunk.content_type
            parts.append(chunk.data)
        return b"".join(parts), content_type

    return fetch


WARM_UP_QUERIES = ["When should I water tomato plants?", "टमाटर के पौधों को कब पानी देना चाहिए?"]
WARM_UP_PASSAGE = ("Water tomato plants early in the morning at the base of the plant. Uneven watering causes blossom "
                   "end rot; mulch reduces evaporation during hot weeks. ") * 12  # ~370 tokens, as indexed passages


def warm_up(k: KnowledgeService) -> None:
    """One inference through each model before readiness. ONNX Runtime allocates its memory arenas and picks kernels
    on the first run; on the stack that first run pushed the first Hindi question's Search past its 1.5 s deadline
    (AGN-DOC-05 §6.1) three attempts in a row, and the farmer saw "knowledge service unavailable"."""
    k.embedder.embed(WARM_UP_QUERIES)
    # RC-045: the shapes a real search uses (full-length passages; rerank_top for the ranker, verify_min for MDL-03),
    # so ONNX Runtime's arenas are sized before the first farmer's question rather than during it.
    shapes = ((k.ranker, k.s.rerank_top), (k.reranker, max(k.s.verify_min, 4)))
    for model, n in shapes:
        if model is not None:
            for q in WARM_UP_QUERIES[:2]:
                model.score(q, [WARM_UP_PASSAGE] * n)


async def startup(app: FastAPI) -> None:
    s: KnowledgeSettings = app.state.settings
    if not hasattr(app.state, "knowledge"):
        embedder, reranker, ranker = await asyncio.to_thread(models.load, s.model_store, s.embedding_model,
                                                             s.reranker_model, s.rerank_max_tokens, s.rerank_threads,
                                                             s.ranker_model)
        app.state.knowledge = KnowledgeService(s, embedder, reranker, media_fetcher(app), ranker=ranker)
    k: KnowledgeService = app.state.knowledge
    await asyncio.to_thread(warm_up, k)
    log.info("knowledge_models", embedding=k.embedder.model_version, reranker=k.reranker.model_version,
                 ranker=k.ranker.model_version if k.ranker else None)
    async with app.state.sessionmaker() as session, session.begin():
        await k.ensure_active_version(session)

    async def models_loaded() -> bool:
        return "@0.0.0" not in k.embedder.model_version or s.environment in ("test", "local")
    app.state.ready_checks = {"models": models_loaded}


async def consumers_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: KnowledgeSettings = app.state.settings
    if not s.kafka_enabled:
        return

    async def added(session, env):
        await app.state.knowledge.index_document(session, env["data"]["document_id"])

    consumer = EventConsumer(bootstrap=s.kafka_bootstrap, group_id="knowledge-service.worker",
                             handlers={"knowledge.document.added.v1": added}, maker=app.state.sessionmaker)
    while not stop.is_set():
        try:
            await consumer.run(stop)
        except Exception as exc:
            log.warning("consumer_restart", error=repr(exc))
            await asyncio.sleep(2)


async def reindex_job(app: FastAPI, stop: asyncio.Event) -> None:
    """Builds a requested index version in batches on one replica, then switches queries to it."""
    if not app.state.settings.reindex_enabled:
        return
    lock = LeaderLock(app.state.redis_rl, "knowledge", "reindex", ttl_ms=120_000)
    while not stop.is_set():
        busy = False
        try:
            if await lock.acquire():
                try:
                    async with app.state.sessionmaker() as session, session.begin():
                        busy = await app.state.knowledge.reindex_step(session)
                finally:
                    await lock.release()
        except Exception as exc:
            log.warning("reindex_failed", error=repr(exc))
        try:
            await asyncio.wait_for(stop.wait(), timeout=0.1 if busy else 10)
        except TimeoutError:
            pass


async def grpc_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: KnowledgeSettings = app.state.settings
    if not s.grpc_port:
        return
    server = grpc_server(_identity(app))
    pbg.add_KnowledgeServicer_to_server(KnowledgeServicer(app), server)
    server.add_insecure_port(f"0.0.0.0:{s.grpc_port}")
    await server.start()
    await stop.wait()
    await server.stop(5)


def build(settings: KnowledgeSettings | None = None) -> FastAPI:
    return create_app(settings or KnowledgeSettings(), [router], on_startup=[startup],
                      background=[outbox_relay_job, consumers_job, reindex_job, grpc_job])


app = build()

"""SVC-06 llm-inference-service entry point (health/metrics on 8106, gRPC on 9106)."""
import asyncio

from agn_common.app import create_app
from agn_common.grpc import ServiceIdentity, grpc_server
from agn_common.logging import get_logger
from agn_proto.agronova.llm.v1 import llm_pb2_grpc as pbg
from fastapi import FastAPI

from app.engine import LlamaEngine
from app.grpc_api import LlmServicer
from app.settings import LlmSettings

log = get_logger(__name__)


async def startup(app: FastAPI) -> None:
    if not hasattr(app.state, "engine_llm"):
        app.state.engine_llm = LlamaEngine(app.state.settings)
    app.state.ready_checks = {"model": lambda: _ready(app)}


async def _ready(app: FastAPI) -> bool:
    return app.state.engine_llm.warm


async def shutdown(app: FastAPI) -> None:
    await app.state.engine_llm.close()


async def warmup_job(app: FastAPI, stop: asyncio.Event) -> None:
    """Warm up at start and re-check while not ready (the host server may start after the container)."""
    s: LlmSettings = app.state.settings
    while not stop.is_set():
        if not app.state.engine_llm.warm and await app.state.engine_llm.warm_up():
            log.info("llm_ready", model_version=app.state.engine_llm.info.model_version)
        try:
            await asyncio.wait_for(stop.wait(), timeout=s.warmup_interval_s)
        except TimeoutError:
            pass


async def grpc_job(app: FastAPI, stop: asyncio.Event) -> None:
    s: LlmSettings = app.state.settings
    if not s.grpc_port:
        return
    identity = getattr(app.state, "service_identity", None) or ServiceIdentity.load(s.service_name, s.secrets_dir)
    server = grpc_server(identity)
    pbg.add_LlmInferenceServicer_to_server(LlmServicer(app.state.engine_llm), server)
    server.add_insecure_port(f"0.0.0.0:{s.grpc_port}")
    await server.start()
    await stop.wait()
    await server.stop(5)


def build(settings: LlmSettings | None = None) -> FastAPI:
    return create_app(settings or LlmSettings(), [], on_startup=[startup], on_shutdown=[shutdown],
                      background=[warmup_job, grpc_job])


app = build()

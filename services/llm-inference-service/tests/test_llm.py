"""SVC-06 serving contract (AGN-DOC-13 §6–7): streaming, model identity, queue limit, readiness, call table."""
import asyncio
import json

import httpx
import pytest
from agn_common.errors import AgnError
from agn_common.model_integrity import record
from app.engine import Completion, LlamaEngine, Token
from app.settings import LlmSettings
from fastapi.testclient import TestClient


def sse(tokens, usage=None, finish="stop"):
    lines = [f"data: {json.dumps({'choices': [{'delta': {'content': t}, 'finish_reason': None}]})}" for t in tokens]
    lines.append(f"data: {json.dumps({'choices': [{'delta': {}, 'finish_reason': finish}]})}")
    lines.append(f"data: {json.dumps({'choices': [], 'usage': usage or {'prompt_tokens': 7, 'completion_tokens': len(tokens)}})}")
    lines.append("data: [DONE]")
    return "\n\n".join(lines) + "\n\n"


def fake_llama(tokens=("Hel", "lo"), delay=0.0, status=200, seen=None):
    async def handler(request: httpx.Request):
        if seen is not None:
            seen.append(json.loads(request.content))
        if delay:
            await asyncio.sleep(delay)
        return httpx.Response(status, text=sse(tokens), headers={"content-type": "text/event-stream"})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://llama")


def settings(tmp_path, **kw):
    return LlmSettings(model_store=str(tmp_path), log_json=False, grpc_port=None, **kw)


def manifest(tmp_path):
    d = tmp_path / "qwen3.5-4b-q4km" / "90862c4"
    d.mkdir(parents=True)
    (d / "model.gguf").write_bytes(b"GGUF")
    (d / "MANIFEST.json").write_text(json.dumps({"model_id": "qwen3.5-4b-q4km", "version": "1.0.0", "quantisation": "Q4_K_M",
                                                 "source": {"revision": "90862c4b9d27"},
                                                 "installed_sha256": record(d)}))
    (tmp_path / "qwen3.5-4b-q4km" / "current").symlink_to("90862c4")


async def collect(engine, **kw):
    return [x async for x in engine.generate([{"role": "user", "content": "hi"}], **kw)]


async def test_streams_tokens_then_completion_with_model_version(tmp_path):
    manifest(tmp_path)
    seen = []
    engine = LlamaEngine(settings(tmp_path), fake_llama(seen=seen))
    out = await collect(engine, max_tokens=64, temperature=0.1, stop=["\n\n"], seed=7)
    assert [t.text for t in out if isinstance(t, Token)] == ["Hel", "lo"]
    done = out[-1]
    assert isinstance(done, Completion) and done.model_version == "qwen3.5-4b-q4km@1.0.0"
    assert (done.prompt_tokens, done.completion_tokens, done.finish_reason) == (7, 2, "stop")
    body = seen[0]
    assert body["stream"] and body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["stop"] == ["\n\n"] and body["seed"] == 7 and body["max_tokens"] == 64


async def test_queue_full_is_resource_exhausted(tmp_path):  # AGN-DOC-13 §6: 2 slots, queue depth 8
    engine = LlamaEngine(settings(tmp_path, slots=1, queue_depth=2), fake_llama(delay=0.2))
    results = await asyncio.gather(*(collect(engine) for _ in range(4)), return_exceptions=True)
    errors = [r for r in results if isinstance(r, AgnError)]
    assert len(errors) == 1 and errors[0].http_status == 429  # 1 running + 2 queued; the 4th is refused


async def test_first_token_deadline_and_unavailable(tmp_path):
    slow = LlamaEngine(settings(tmp_path, first_token_timeout_s=0.05), fake_llama(delay=0.3))
    with pytest.raises(AgnError) as exc:
        await collect(slow)
    assert exc.value.code == "PLT_TIMEOUT"

    async def refuse(request):
        raise httpx.ConnectError("refused")
    down = LlamaEngine(settings(tmp_path), httpx.AsyncClient(transport=httpx.MockTransport(refuse), base_url="http://x"))
    with pytest.raises(AgnError) as exc:
        await collect(down)
    assert exc.value.code == "PLT_SERVICE_UNAVAILABLE"
    assert await down.warm_up() is False


def test_ready_only_after_warm_up(tmp_path):
    from app.main import build
    app = build(settings(tmp_path))

    async def refuse(request):
        raise httpx.ConnectError("refused")
    app.state.engine_llm = LlamaEngine(settings(tmp_path), httpx.AsyncClient(transport=httpx.MockTransport(refuse),
                                                                             base_url="http://x"))
    import fakeredis.aioredis
    app.state.redis = app.state.redis_rl = fakeredis.aioredis.FakeRedis()
    with TestClient(app) as c:
        assert c.get("/health/live").status_code == 200  # liveness is independent of the model
        r = c.get("/health/ready")
        assert r.status_code == 503 and r.json()["checks"]["model"] == "not ready"
        app.state.engine_llm.http = fake_llama()
        c.portal.call(app.state.engine_llm.warm_up)
        assert c.get("/health/ready").status_code == 200


async def test_grpc_generate_and_call_table(tmp_path):
    from agn_common.grpc import ServiceClient, ServiceIdentity, grpc_server
    from agn_proto.agronova.llm.v1 import llm_pb2 as pb
    from agn_proto.agronova.llm.v1 import llm_pb2_grpc as pbg
    from app.grpc_api import LlmServicer
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    manifest(tmp_path)
    key = Ed25519PrivateKey.generate()
    pubs = {n: key.public_key() for n in ("llm-inference-service", "assistant-service", "community-service")}
    server = grpc_server(ServiceIdentity("llm-inference-service", key, pubs))
    pbg.add_LlmInferenceServicer_to_server(LlmServicer(LlamaEngine(settings(tmp_path), fake_llama())), server)
    port = server.add_insecure_port("127.0.0.1:0")
    await server.start()
    try:
        client = ServiceClient(ServiceIdentity("assistant-service", key, pubs), "llm-inference-service",
                               f"127.0.0.1:{port}", pbg.LlmInferenceStub)
        chunks = [c async for c in client.stream("Generate", pb.GenerateRequest(
            messages=[pb.ChatMessage(role="user", content="hi")], max_tokens=16))]
        assert "".join(c.token.text for c in chunks if c.HasField("token")) == "Hello"
        assert chunks[-1].completion.model_version == "qwen3.5-4b-q4km@1.0.0"
        info = await client.call("ModelInfo", pb.ModelInfoRequest())
        assert (info.model_id, info.quantization, info.context_length) == ("qwen3.5-4b-q4km", "Q4_K_M", 4096)
        with pytest.raises(RuntimeError, match="not in the call table"):
            ServiceClient(ServiceIdentity("community-service", key, pubs), "llm-inference-service", f"127.0.0.1:{port}",
                          pbg.LlmInferenceStub)
        await client.close()
    finally:
        await server.stop(0)


def test_tampered_model_stops_startup(tmp_path):  # AGN-DOC-20 §10
    from agn_common.model_integrity import ModelIntegrityError
    from app.engine import load_model_info
    manifest(tmp_path)
    (tmp_path / "qwen3.5-4b-q4km" / "90862c4" / "model.gguf").write_bytes(b"EVIL")
    with pytest.raises(ModelIntegrityError, match="changed model.gguf"):
        load_model_info(settings(tmp_path))

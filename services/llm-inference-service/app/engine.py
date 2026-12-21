"""Adapter from Generate (AGN-DOC-06 §7) to llama-server's OpenAI-compatible streaming API, with slot and queue
limits, warm-up and model identity (AGN-DOC-13 §6–7)."""
import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import httpx
from agn_common import metrics
from agn_common.errors import AgnError
from agn_common.logging import get_logger
from agn_common.model_integrity import verify_model
from prometheus_client import Counter, Gauge, Histogram

from app.settings import LlmSettings

log = get_logger(__name__)
SERVICE = "llm-inference-service"
TTFT = Histogram("agn_llm_time_to_first_token_seconds", "Time to first token", buckets=(0.1, 0.25, 0.5, 1, 2, 5, 10))
TPS = Histogram("agn_llm_tokens_per_second", "Generation speed", buckets=(5, 10, 20, 40, 80, 160))
QUEUE = Gauge("agn_llm_queue_depth", "Requests waiting for a slot")
ERRORS = Counter("agn_llm_errors_total", "Generation errors", ["kind"])


@dataclass
class Token:
    text: str
    index: int


@dataclass
class Completion:
    finish_reason: str
    prompt_tokens: int
    completion_tokens: int
    model_version: str


@dataclass
class ModelInfo:
    model_id: str
    version: str
    revision: str
    quantization: str
    context_length: int

    @property
    def model_version(self) -> str:  # AGN-DOC-13 §7: <model-id>@<semver>
        return f"{self.model_id}@{self.version}"


def load_model_info(s: LlmSettings) -> ModelInfo:
    manifest = Path(s.model_store) / s.model_id / "current" / "MANIFEST.json"
    if manifest.exists():
        # AGN-DOC-20 §10: llama-server loads this GGUF from the same store, so a mismatch stops the service at startup
        m = verify_model(manifest.parent)
        return ModelInfo(m["model_id"], m["version"], m["source"]["revision"], m["quantisation"], s.context_length)
    return ModelInfo(s.model_id, "0.0.0", "unknown", "unknown", s.context_length)


class LlamaEngine:
    def __init__(self, s: LlmSettings, http: httpx.AsyncClient | None = None) -> None:
        self.s = s
        self.http = http or httpx.AsyncClient(base_url=s.llama_url, timeout=httpx.Timeout(s.total_timeout_s, connect=2.0))
        self.info = load_model_info(s)
        self.slots = asyncio.Semaphore(s.slots)
        self.waiting = 0
        self.warm = False

    async def warm_up(self) -> bool:
        """Ready only after one short generation succeeds."""
        try:
            async for _ in self.generate([{"role": "user", "content": "Say OK."}], max_tokens=2, temperature=0.0):
                pass
            self.warm = True
        except Exception as exc:
            self.warm = False
            log.warning("llm_warmup_failed", error=repr(exc))
        return self.warm

    async def generate(self, messages: list[dict], max_tokens: int = 512, temperature: float = 0.2,
                       stop: list[str] | None = None, seed: int | None = None) -> AsyncIterator[Token | Completion]:
        if not messages:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "messages", "reason": "REQUIRED"}])
        if self.waiting >= self.s.queue_depth:
            ERRORS.labels("queue_full").inc()
            raise AgnError("PLT_RATE_LIMITED", "The assistant is busy. Please try again.", http_status=429)
        self.waiting += 1
        QUEUE.set(self.waiting)
        try:
            await self.slots.acquire()
        finally:
            self.waiting -= 1
            QUEUE.set(self.waiting)
        try:
            with metrics.model_call(SERVICE, self.info.model_id, self.info.version):
                async for item in self._stream(messages, max_tokens, temperature, stop, seed):
                    yield item
        finally:
            self.slots.release()

    async def _stream(self, messages, max_tokens, temperature, stop, seed) -> AsyncIterator[Token | Completion]:
        body = {"messages": messages, "max_tokens": max(1, min(max_tokens or 512, self.s.context_length)),
                "temperature": temperature, "stream": True, "stream_options": {"include_usage": True},
                # Qwen3 thinking mode off: the assistant needs short, cited answers within the latency budget.
                "chat_template_kwargs": {"enable_thinking": False}}
        if stop:
            body["stop"] = list(stop)
        if seed:
            body["seed"] = seed
        start = time.perf_counter()
        first = None
        index = 0
        state = {"finish": "stop", "usage": {}}
        queue: asyncio.Queue = asyncio.Queue()
        end = object()

        async def read() -> None:
            try:
                async with self.http.stream("POST", "/v1/chat/completions", json=body) as resp:
                    if resp.status_code == 503:
                        raise AgnError("PLT_SERVICE_UNAVAILABLE")
                    if resp.status_code >= 400:
                        raise AgnError("PLT_INTERNAL", f"llama-server returned {resp.status_code}")
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        chunk = json.loads(data)
                        state["usage"] = chunk.get("usage") or state["usage"]
                        for choice in chunk.get("choices", []):
                            text = (choice.get("delta") or {}).get("content") or ""
                            if text:
                                await queue.put(text)
                            state["finish"] = choice.get("finish_reason") or state["finish"]
                await queue.put(end)
            except Exception as exc:  # handed to the consumer
                await queue.put(exc)

        reader = asyncio.create_task(read())
        try:
            while True:
                # First token within first_token_timeout_s; the whole answer within total_timeout_s.
                budget = (self.s.first_token_timeout_s if first is None
                          else self.s.total_timeout_s - (time.perf_counter() - start))
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=max(budget, 0.001))
                except TimeoutError as exc:
                    ERRORS.labels("timeout").inc()
                    raise AgnError("PLT_TIMEOUT") from exc
                if item is end:
                    break
                if isinstance(item, AgnError):
                    raise item
                if isinstance(item, httpx.HTTPError):
                    ERRORS.labels("unavailable").inc()
                    self.warm = False
                    raise AgnError("PLT_SERVICE_UNAVAILABLE") from item
                if isinstance(item, Exception):
                    raise AgnError("PLT_INTERNAL", "Generation failed.") from item
                if first is None:
                    first = time.perf_counter()
                    TTFT.observe(first - start)
                yield Token(item, index)
                index += 1
        finally:
            reader.cancel()  # caller gone or deadline passed: stop llama-server work (AGN-DOC-13 §7)
        finish, usage = state["finish"], state["usage"]
        n = usage.get("completion_tokens", index)
        if first is not None and n:
            TPS.observe(n / max(time.perf_counter() - first, 1e-3))
        yield Completion("length" if finish == "length" else "stop", usage.get("prompt_tokens", 0), n,
                         self.info.model_version)

    async def close(self) -> None:
        await self.http.aclose()

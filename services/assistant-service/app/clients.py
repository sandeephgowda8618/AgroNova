"""gRPC clients for the assistant's downstream calls (call table rows 4–9, RC-018 for knowledge Score). Transport and
availability failures become graph.Unavailable; domain errors the farmer must see (VOX_AUDIO_INVALID) pass through."""
from collections.abc import AsyncIterator

import grpc
from agn_common.errors import AgnError
from agn_common.grpc import ServiceClient, ServiceIdentity, to_agn_error
from agn_common.resilience import record_fallback
from agn_proto.agronova.disease.v1 import disease_pb2 as dp
from agn_proto.agronova.disease.v1 import disease_pb2_grpc as dpg
from agn_proto.agronova.knowledge.v1 import knowledge_pb2 as kp
from agn_proto.agronova.knowledge.v1 import knowledge_pb2_grpc as kpg
from agn_proto.agronova.llm.v1 import llm_pb2 as lp
from agn_proto.agronova.llm.v1 import llm_pb2_grpc as lpg
from agn_proto.agronova.market.v1 import market_pb2 as mp
from agn_proto.agronova.market.v1 import market_pb2_grpc as mpg
from agn_proto.agronova.profile.v1 import profile_pb2 as pp
from agn_proto.agronova.profile.v1 import profile_pb2_grpc as ppg
from agn_proto.agronova.speech.v1 import speech_pb2 as sp
from agn_proto.agronova.speech.v1 import speech_pb2_grpc as spg

from app.graph import Unavailable
from app.settings import AssistantSettings

PASS_THROUGH = {"VOX_AUDIO_INVALID", "PLT_NOT_FOUND", "PLT_VALIDATION_FAILED"}


class GrpcClients:
    def __init__(self, identity: ServiceIdentity, s: AssistantSettings) -> None:
        self.knowledge = ServiceClient(identity, "knowledge-service", s.knowledge_grpc_target, kpg.KnowledgeStub)
        self.llm = ServiceClient(identity, "llm-inference-service", s.llm_grpc_target, lpg.LlmInferenceStub)
        self.speech = ServiceClient(identity, "speech-language-service", s.speech_grpc_target, spg.SpeechStub)
        self.market = ServiceClient(identity, "market-data-service", s.market_grpc_target, mpg.MarketDataStub)
        self.disease = ServiceClient(identity, "disease-service", s.disease_grpc_target, dpg.DiseaseStub)
        self.profile = ServiceClient(identity, "profile-service", s.profile_grpc_target, ppg.ProfileStub)
        self.llm_model_version: str | None = None

    async def _call(self, client: ServiceClient, method: str, request):
        try:
            return await client.call(method, request)
        except AgnError as exc:
            if exc.code in PASS_THROUGH:
                raise
            record_fallback("assistant-service", client.callee, method)
            raise Unavailable(f"{client.callee}.{method}: {exc.code}") from exc

    # speech (FR-VOX-001, 002, 006)
    async def transcribe(self, media_id: str, hint: str) -> dict:
        r = await self._call(self.speech, "Transcribe", sp.TranscribeRequest(media_id=media_id, language_hint=hint))
        return {"text": r.text, "language": r.language, "confidence": r.confidence, "model_version": r.model_version}

    async def detect_language(self, text: str) -> tuple[str, float]:
        r = await self._call(self.speech, "DetectLanguage", sp.DetectLanguageRequest(text=text))
        return r.language, r.probability

    async def translate(self, text: str, source: str, target: str) -> str:
        r = await self._call(self.speech, "Translate", sp.TranslateRequest(text=text, source_language=source,
                                                                          target_language=target, use_glossary=True))
        return r.text

    async def synthesize(self, text: str, language: str, part: int = 0) -> dict:
        """One short chunk of the spoken answer (AGN-DOC-15 §8, RC-035); `parts` says how many there are."""
        r = await self._call(self.speech, "Synthesize", sp.SynthesizeRequest(text=text, language=language, part=part))
        return {"media_id": r.media_id, "duration_s": round(r.duration_s, 2), "model_version": r.model_version,
                "part": r.part, "parts": r.parts, "text": r.text, "audio_url": r.audio_url}

    # knowledge (§4, §7)
    async def search(self, q_en: str, q_orig: str | None, language: str, top_k: int,
                     crop_ids: list[str] | None = None) -> tuple[list[dict], int]:
        r = await self._call(self.knowledge, "Search", kp.SearchRequest(
            query=q_en, language=language, top_k=top_k, original_query=q_orig or "",
            filters=kp.SearchFilters(crop_ids=crop_ids or [])))
        return [{"chunk_id": p.chunk_id, "document_id": p.document_id, "text": p.text, "title": p.title,
                 "publisher": p.publisher, "section": p.section, "language": p.language,
                 "rerank_score": float(p.rerank_score), "crop_ids": list(p.crop_ids)} for p in r.passages], r.index_version

    async def score(self, pairs: list[tuple[str, str]]) -> list[float]:
        r = await self._call(self.knowledge, "Score", kp.ScoreRequest(
            pairs=[kp.ScorePair(query=q, passage=p) for q, p in pairs]))
        return list(r.scores)

    # llm (MDL-01): streamed tokens; the completion's model version is kept for the turn
    async def generate(self, messages: list[dict], max_tokens: int, temperature: float,
                       stop: list[str]) -> AsyncIterator[str]:
        req = lp.GenerateRequest(messages=[lp.ChatMessage(role=m["role"], content=m["content"]) for m in messages],
                                 max_tokens=max_tokens, temperature=temperature, stop=stop)
        try:
            async for chunk in self.llm.stream("Generate", req):
                if chunk.HasField("token"):
                    yield chunk.token.text
                elif chunk.HasField("completion"):
                    self.llm_model_version = chunk.completion.model_version or self.llm_model_version
        except grpc.aio.AioRpcError as exc:
            record_fallback("assistant-service", "llm-inference-service", "Generate")
            raise Unavailable(f"llm-inference-service.Generate: {to_agn_error(exc).code}") from exc
        except AgnError as exc:  # breaker open, bulkhead full or no time left: refused before sending
            record_fallback("assistant-service", "llm-inference-service", "Generate")
            raise Unavailable(f"llm-inference-service.Generate: {exc.code}") from exc

    # tools (§10)
    async def latest_price(self, commodity_id: int, market_code: str | None, district: str | None) -> dict:
        req = (mp.GetLatestPriceRequest(commodity_id=commodity_id, market_id=market_code) if market_code
               else mp.GetLatestPriceRequest(commodity_id=commodity_id, district_code=district or ""))
        try:
            r = await self._call(self.market, "GetLatestPrice", req)
        except AgnError as exc:
            raise Unavailable(exc.code) from exc
        return {"modal": r.modal, "min": r.min, "max": r.max, "unit": r.unit, "arrivals_t": r.arrivals_t,
                "trade_date": r.trade_date, "stale": r.stale, "source": r.source, "market_id": r.market_id}

    async def list_diagnoses(self, user_id: str, limit: int) -> list[dict]:
        r = await self._call(self.disease, "ListDiagnoses", dp.ListDiagnosesRequest(user_id=user_id, limit=limit))
        return [{"id": x.id, "crop": x.crop, "top_class": x.top_class, "confidence": x.confidence, "outcome": x.outcome,
                 "created_at": x.created_at} for x in r.diagnoses]

    async def profile_of(self, user_id: str) -> dict:
        try:
            r = await self._call(self.profile, "GetProfile", pp.GetProfileRequest(user_id=user_id))
        except (Unavailable, AgnError):
            return {}
        return {"language": r.language, "state_code": r.state_code, "district_code": r.district_code,
                "crops": list(r.crops)}

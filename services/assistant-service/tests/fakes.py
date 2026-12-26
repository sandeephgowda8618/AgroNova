"""Deterministic stand-ins for the assistant's downstream services, with the AGN-DOC-06 shapes (as in
proto/test_assistant.py). Model quality is evaluated separately (AGN-DOC-14 §12)."""
import re
import uuid

from app.graph import Unavailable


def passage(text: str, title: str, score: float, publisher: str = "ICAR-IIHR", section: str = "4.2",
            crops: list[str] | None = None) -> dict:
    return {"chunk_id": str(uuid.uuid4()), "document_id": str(uuid.uuid4()), "text": text, "title": title,
            "publisher": publisher, "section": section, "language": "en", "rerank_score": score,
            "crop_ids": crops or ["tomato"]}


BLIGHT = [
    passage("Late blight of tomato spreads fast in cool, wet weather. Remove and destroy infected leaves and fruits.",
            "Tomato IPM package", 0.92),
    passage("Spray mancozeb 75% WP at 2.5 g per litre of water at the first sign of late blight, and repeat after "
            "10 days if wet weather continues.", "Tomato late blight advisory", 0.81, "KVK Kolar", "2"),
    passage("Wear gloves, a mask and full sleeves while spraying, and wash hands with soap afterwards.",
            "Safe use of pesticides", 0.55, "Directorate of Plant Protection", "1"),
]


def words(t: str) -> set[str]:
    return set(re.findall(r"[a-z0-9.]+", t.lower())) - {"the", "and", "of", "a", "in", "at", "to", "if", "it", "is"}


class FakeClients:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.passages: list[dict] = list(BLIGHT)
        self.drafts: list[str | Exception] = []
        self.rewrites: list[str] = []
        self.calls: list[tuple] = []
        self.crop_filters: list[list[str]] = []
        self.search_down = False
        self.translate_down = False
        self.detected = ("en", 0.99)
        self.transcript = {"text": "how to control late blight in tomato", "language": "en", "confidence": 0.9,
                           "model_version": "whisper-small@1.0.0"}
        self.price = {"modal": 2134.0, "min": 1800.0, "max": 2500.0, "unit": "INR/quintal", "arrivals_t": 120.0,
                      "trade_date": "2026-12-18", "stale": True, "source": "AGMARKNET via data.gov.in (GODL-India)",
                      "market_id": "KA-kolar"}
        self.diagnoses: list[dict] = []
        self.llm_model_version = None

    async def translate(self, text, source, target):
        self.calls.append(("translate", source, target, text))
        if self.translate_down:
            raise Unavailable("speech")
        if target == "en":
            return re.sub(r"^\[\w\w\] ", "", text).replace("ಟೊಮೆಟೊ ಅಂಗಮಾರಿ", "tomato late blight")
        return f"[{target}] {text}"

    async def detect_language(self, text):
        return self.detected

    async def transcribe(self, media_id, hint):
        self.calls.append(("transcribe", media_id))
        return dict(self.transcript)

    async def synthesize(self, text, language, part=0):
        self.calls.append(("synthesize", language, part))
        return {"media_id": str(uuid.uuid4()), "duration_s": 1.4, "model_version": "indic-parler-tts@1.0.0",
                "part": part, "parts": 3, "text": f"chunk {part}",
                "audio_url": f"http://localhost:9000/tts-cache/{part}?sig={len(self.calls)}"}

    async def search(self, q_en, q_orig, language, top_k, crop_ids=None):
        self.calls.append(("search", q_en, q_orig))
        self.crop_filters.append(list(crop_ids or []))
        if self.search_down:
            raise Unavailable("knowledge")
        return [p for p in self.passages if not crop_ids or set(crop_ids) & set(p.get("crop_ids") or [])], 1

    async def score(self, pairs):
        self.calls.append(("score", len(pairs)))
        out = []
        for q, p in pairs:  # word overlap stands in for the MDL-03 cross-encoder (as in the prototype)
            w = words(q)
            out.append(0.9 if w and len(w & words(p)) / len(w) >= 0.5 else 0.1)
        return out

    async def generate(self, messages, max_tokens, temperature, stop):
        system = messages[0]["content"]
        if system.startswith("Rewrite"):
            self.calls.append(("rewrite", messages[-1]["content"]))
            last = messages[-1]["content"].rsplit("Farmer: ", 1)[-1].split("\n")[0]
            yield self.rewrites.pop(0) if self.rewrites else last
            return
        self.calls.append(("generate", "Copy facts from the passages closely" in system, messages[-1]["content"]))
        draft = self.drafts.pop(0) if self.drafts else "NO_ANSWER"
        if isinstance(draft, Exception):
            raise draft
        for i in range(0, len(draft), 7):  # stream in small pieces
            yield draft[i:i + 7]
        self.llm_model_version = "qwen3.5-4b-q4km@1.0.0"

    async def latest_price(self, commodity_id, market_code, district):
        self.calls.append(("price", commodity_id, market_code, district))
        return dict(self.price)

    async def list_diagnoses(self, user_id, limit):
        self.calls.append(("diagnoses", user_id))
        return list(self.diagnoses)

    async def profile_of(self, user_id):
        return {"language": "en", "state_code": "KA", "district_code": "KA-KLR", "crops": ["tomato"]}

    def called(self, name: str) -> list[tuple]:
        return [c for c in self.calls if c[0] == name]

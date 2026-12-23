"""disease-service: diagnosis pipeline (AGN-DOC-16 §2), guidance (§9), feedback and consent (§10, BR-DIS-004),
model registry, promotion gate and rollback (§11, BR-DIS-005, Q-DIS-001 … 005)."""
import asyncio
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agn_common import metrics
from agn_common.errors import AgnError
from agn_common.ids import uuid7
from agn_common.logging import get_logger
from agn_common.outbox import add_event
from agn_common.pagination import encode_cursor
from agn_common.resilience import record_fallback, start_detached
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import vision
from app.settings import DiseaseSettings

SERVICE = "disease-service"
MODEL = "leaf-classifier"
RETAKE = {  # AGN-DOC-16 §3 retake guidance
    "TOO_SMALL": "Move closer so the leaf fills the frame.",
    "TOO_DARK": "Take the photo in daylight or open shade.",
    "TOO_BRIGHT": "Avoid direct sun on the leaf; shade it with your hand.",
    "BLURRED": "Hold the phone steady and tap the leaf to focus.",
    "NOT_A_LEAF": "Take a close photo of one leaf of a supported crop: tomato, potato, maize, rice or wheat.",
}
log = get_logger(__name__)
GetImage = Callable[[str], Awaitable[bytes]]


def iso(v: datetime | None) -> str | None:
    return v.astimezone(UTC).isoformat().replace("+00:00", "Z") if v else None


class Models:
    """Active classifier (reloaded on promotion), the leaf gate, and the versions found in the local model store."""

    def __init__(self, s: DiseaseSettings) -> None:
        self.s = s
        self.classifier: vision.Classifier | None = None
        self.active_version: str | None = None
        self._gate: vision.LeafGate | None = None

    @property
    def root(self) -> Path:
        return Path(self.s.model_store) / self.s.classifier_model

    def gate(self) -> vision.LeafGate | None:
        if self._gate is None:
            for name in (self.s.gate_model, self.s.gate_fallback_model):  # RC-041: INT8 when installed
                path = Path(self.s.model_store) / name / "current"
                if (path / "image_encoder.onnx").exists():
                    self._gate = vision.LeafGate(path, self.s.threads)
                    break
        return self._gate

    def store_versions(self) -> list[vision.Card]:
        if not self.root.exists():
            return []
        return [vision.load_card(p) for p in sorted(self.root.iterdir()) if (p / "card.json").exists()]

    def load(self, version: str | None) -> None:
        if version == self.active_version and self.classifier is not None:
            return
        self.classifier = vision.Classifier(self.root / version, self.s.threads) if version else None
        self.active_version = version
        log.info("classifier_loaded", version=version)


class DiseaseService:
    def __init__(self, settings: DiseaseSettings, models: Models, redis, *, get_image: GetImage | None = None,
                 search=None, translate=None, synthesize=None) -> None:
        self.s, self.models, self.redis = settings, models, redis
        self.get_image, self.search, self.translate, self.synthesize = get_image, search, translate, synthesize
        self.inflight = 0

    # ------------------------------------------------------------------ model registry (API-08-008 … 010)
    async def sync_versions(self, session: AsyncSession) -> None:
        """Register versions the training job placed in the model store as candidates."""
        for card in self.models.store_versions():
            await session.execute(text(
                "INSERT INTO model_versions (id, model_name, version, status, mlflow_run_id, metrics, thresholds, licence, "
                "checksum) VALUES (:id, :m, :v, 'CANDIDATE', :run, CAST(:met AS jsonb), CAST(:thr AS jsonb), :lic, :sum) "
                "ON CONFLICT (model_name, version) DO NOTHING"),
                {"id": uuid7(), "m": MODEL, "v": card.version, "run": card.run_id[:40] or "local",
                 "met": json.dumps({**card.metrics, "classes": card.classes, "temperature": card.temperature}),
                 "thr": json.dumps(card.thresholds), "lic": card.licence, "sum": card.checksum[:64]})

    async def active(self, session: AsyncSession) -> tuple[uuid.UUID, str, dict] | None:
        row = (await session.execute(text(  # Q-DIS-003
            "SELECT id, version, thresholds FROM model_versions WHERE model_name = :m AND status = 'ACTIVE'"),
            {"m": MODEL})).first()
        return (row.id, row.version, row.thresholds) if row else None

    async def refresh_model(self, session: AsyncSession) -> None:
        act = await self.active(session)
        await asyncio.to_thread(self.models.load, act[1] if act else None)

    async def list_models(self, session: AsyncSession) -> dict[str, Any]:
        rows = (await session.execute(text(
            "SELECT * FROM model_versions WHERE model_name = :m ORDER BY created_at DESC"), {"m": MODEL})).all()
        return {"items": [{"version": r.version, "status": r.status.lower(), "metrics": r.metrics,
                           "thresholds": r.thresholds, "licence": r.licence, "promoted_at": iso(r.promoted_at),
                           "created_at": iso(r.created_at)} for r in rows]}

    async def promote(self, session: AsyncSession, actor_id: str, version: str) -> dict[str, Any]:
        cand = (await session.execute(text(
            "SELECT * FROM model_versions WHERE model_name = :m AND version = :v FOR UPDATE"),
            {"m": MODEL, "v": version})).first()
        if cand is None:
            raise AgnError("PLT_NOT_FOUND")
        cur = (await session.execute(text(
            "SELECT * FROM model_versions WHERE model_name = :m AND status = 'ACTIVE' FOR UPDATE"), {"m": MODEL})).first()
        reasons = self.gate_reasons(cand.metrics, cand.licence, cur.metrics if cur else None)
        if cand.status != "CANDIDATE":
            reasons.insert(0, {"field": "status", "reason": f"NOT_CANDIDATE:{cand.status.lower()}"})
        if reasons:
            await self._audit(session, actor_id, "disease.model.promote", version, "refused",
                              ",".join(r["reason"] for r in reasons))
            raise AgnError("DIS_PROMOTION_REFUSED", "This model does not meet the promotion criteria.",
                           rule="BR-DIS-005", details=reasons)
        await session.execute(text(  # Q-DIS-004: demote first, then promote
            "UPDATE model_versions SET status = 'PREVIOUS', updated_at = now() WHERE model_name = :m AND status = 'ACTIVE'"),
            {"m": MODEL})
        await session.execute(text(
            "UPDATE model_versions SET status = 'ACTIVE', promoted_at = now(), promoted_by = :by WHERE model_name = :m "
            "AND version = :v AND status = 'CANDIDATE' RETURNING id"), {"m": MODEL, "v": version, "by": uuid.UUID(actor_id)})
        await self._keep_two_previous(session)
        await self._promoted(session, actor_id, version, cur.version if cur else "", "promote")
        return {"version": version, "status": "active", "previous_version": cur.version if cur else None}

    @staticmethod
    def gate_reasons(m: dict, licence: str, current: dict | None) -> list[dict]:
        """BR-DIS-005: test macro F1 ≥ 0.90 and ≥ current; field macro F1 ≥ current − 0.01; ECE ≤ 0.05; p95 latency
        ≤ 1.5 s (NFR-DIS-PERF-001); licence recorded."""
        out = []

        def num(d: dict | None, k: str) -> float | None:
            v = (d or {}).get(k)
            return float(v) if v is not None else None
        f1, ece, p95 = num(m, "test_macro_f1"), num(m, "ece"), num(m, "p95_latency_ms")
        if f1 is None or f1 < 0.90:
            out.append({"field": "test_macro_f1", "reason": "BELOW_0.90"})
        if current and f1 is not None and num(current, "test_macro_f1") is not None and f1 < num(current, "test_macro_f1"):
            out.append({"field": "test_macro_f1", "reason": "BELOW_CURRENT"})
        cur_field = num(current, "field_macro_f1")
        if cur_field is not None:
            field = num(m, "field_macro_f1")
            if field is None or field < cur_field - 0.01:
                out.append({"field": "field_macro_f1", "reason": "MORE_THAN_1_POINT_BELOW_CURRENT"})
        if ece is None or ece > 0.05:
            out.append({"field": "ece", "reason": "ABOVE_0.05"})
        if p95 is None or p95 > 1500:
            out.append({"field": "p95_latency_ms", "reason": "ABOVE_1500"})
        if not licence:
            out.append({"field": "licence", "reason": "MISSING"})
        return out

    async def rollback(self, session: AsyncSession, actor_id: str) -> dict[str, Any]:
        prev = (await session.execute(text(
            "SELECT version FROM model_versions WHERE model_name = :m AND status = 'PREVIOUS' "
            "ORDER BY promoted_at DESC NULLS LAST LIMIT 1 FOR UPDATE"), {"m": MODEL})).first()
        if prev is None:
            raise AgnError("PLT_CONFLICT", "There is no previous version to roll back to.")
        cur = (await session.execute(text(
            "UPDATE model_versions SET status = 'ARCHIVED', updated_at = now() WHERE model_name = :m AND status = 'ACTIVE' "
            "RETURNING version"), {"m": MODEL})).first()
        await session.execute(text(
            "UPDATE model_versions SET status = 'ACTIVE', promoted_at = now(), promoted_by = :by WHERE model_name = :m "
            "AND version = :v"), {"m": MODEL, "v": prev.version, "by": uuid.UUID(actor_id)})
        await self._promoted(session, actor_id, prev.version, cur.version if cur else "", "rollback")
        return {"version": prev.version, "status": "active", "previous_version": cur.version if cur else None}

    async def _keep_two_previous(self, session: AsyncSession) -> None:
        await session.execute(text(
            "UPDATE model_versions SET status = 'ARCHIVED' WHERE id IN (SELECT id FROM model_versions WHERE model_name = :m "
            "AND status = 'PREVIOUS' ORDER BY promoted_at DESC NULLS LAST OFFSET 2)"), {"m": MODEL})

    async def _promoted(self, session: AsyncSession, actor_id: str, version: str, previous: str, action: str) -> None:
        await add_event(session, "disease.model.promoted.v1", SERVICE, MODEL, {
            "model_name": MODEL, "version": version, "previous_version": previous, "action": action})
        await self._audit(session, actor_id, f"disease.model.{action}", version, "success")
        try:
            await self.redis.delete("agn:disease:active_model")
        except Exception:
            pass

    async def _audit(self, session: AsyncSession, actor_id: str, action: str, target: str, outcome: str,
                     reason: str | None = None) -> None:
        data = {"actor_id": actor_id, "actor_role": "admin", "action": action, "target_type": "disease_model",
                "target_id": target, "outcome": outcome, "occurred_at": iso(datetime.now(UTC))}
        if reason:
            data["reason"] = reason[:300]
        await add_event(session, "platform.audit.recorded.v1", SERVICE, actor_id, data)

    # ------------------------------------------------------------------ diagnosis (API-08-001, SD-03/SD-04)
    async def create(self, session: AsyncSession, user_id: str, media_id: str, crop_hint: str | None) -> dict[str, Any]:
        try:
            mid = uuid.UUID(media_id)
        except ValueError as exc:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "media_id", "reason": "INVALID"}]) from exc
        did = uuid7()
        queued = self.inflight >= self.s.max_inflight
        await session.execute(text(
            "INSERT INTO diagnoses (id, user_id, media_id, crop_hint, status) VALUES (:id, :u, :m, :c, "
            "CAST(:st AS diagnosis))"), {"id": did, "u": uuid.UUID(user_id), "m": mid, "c": crop_hint,
                                         "st": "QUEUED" if queued else "PROCESSING"})
        if queued:
            data = {"diagnosis_id": str(did), "user_id": user_id, "media_id": media_id}
            if crop_hint:
                data["crop_hint"] = crop_hint
            await add_event(session, "disease.diagnosis.requested.v1", SERVICE, str(did), data)
        return {"diagnosis_id": str(did), "queued": queued}

    async def process(self, session: AsyncSession, diagnosis_id: str, *, notify: bool) -> dict[str, Any]:
        """Steps 4–9 of AGN-DOC-16 §2. Returns the stored result; rejection reasons are part of the result."""
        did = uuid.UUID(diagnosis_id)
        d = (await session.execute(text("SELECT * FROM diagnoses WHERE id = :id FOR UPDATE"), {"id": did})).first()
        if d is None or d.status not in ("RECEIVED", "QUEUED", "PROCESSING"):
            return {}
        await session.execute(text("UPDATE diagnoses SET status = 'PROCESSING' WHERE id = :id"), {"id": did})
        if self.get_image is None:
            raise AgnError("PLT_SERVICE_UNAVAILABLE")
        raw = await self.get_image(str(d.media_id))
        self.inflight += 1
        try:
            result = await asyncio.to_thread(self._analyse, raw, d.crop_hint)
        finally:
            self.inflight -= 1
        act = await self.active(session) if result.get("state") not in ("REJECTED", "UNSUPPORTED", "FAILED") else None
        state = result["state"]
        status = {"UNSUPPORTED": "REJECTED"}.get(state, state)
        top = result.get("top3") or []
        metrics.DIAGNOSES.labels(status, d.crop_hint or "unknown").inc()
        await session.execute(text(
            "UPDATE diagnoses SET status = CAST(:st AS diagnosis), top_class_code = :tc, top_probability = :tp, "
            "model_version_id = :mv, quality = CAST(:q AS jsonb), rejection_reason = :rr, processed_at = now() "
            "WHERE id = :id"),
            {"st": status, "tc": top[0][0] if top else None, "tp": top[0][1] if top else None,
             "mv": act[0] if act else None, "q": json.dumps(result.get("quality") or {}),
             "rr": result.get("reason"), "id": did})
        for rank, (code, p) in enumerate(top, start=1):
            await session.execute(text(
                "INSERT INTO predictions (diagnosis_id, rank, class_code, probability) VALUES (:d, :r, :c, :p)"),
                {"d": did, "r": rank, "c": code, "p": p})
        if notify and status != "FAILED":  # queued path: notification-service tells the farmer (FR-DIS-010)
            data = {"diagnosis_id": diagnosis_id, "user_id": str(d.user_id), "outcome": status.lower(),
                    "model_version": f"{MODEL}@{self.models.active_version or 'none'}"}
            if top:
                data.update(top_class=top[0][0], confidence=top[0][1])
            await add_event(session, "disease.diagnosis.completed.v1", SERVICE, str(d.user_id), data)
        return result

    def _analyse(self, raw: bytes, crop_hint: str | None) -> dict[str, Any]:
        try:
            im = vision.decode(raw, self.s.image_max_bytes)
        except vision.UnsupportedImage as exc:
            return {"state": "UNSUPPORTED", "reason": str(exc)}
        reason, q = vision.quality(im, self.s.min_px, self.s.brightness, self.s.min_laplacian_var)
        if reason:
            return {"state": "REJECTED", "reason": reason, "quality": q}
        gate = self.models.gate()
        if gate:
            with metrics.model_call(SERVICE, *metrics.split_model(getattr(gate, "version", "leaf-gate"))):
                leaf = gate.score(im)
        else:
            leaf = 1.0
        q["leaf_score"] = leaf
        if leaf < self.s.gate_min_leaf_score:
            return {"state": "REJECTED", "reason": "NOT_A_LEAF", "quality": q}
        clf = self.models.classifier
        if clf is None:
            return {"state": "FAILED", "reason": "NO_ACTIVE_MODEL", "quality": q}
        version = self.models.active_version or "none"
        with metrics.model_call(SERVICE, MODEL, version):
            probs = clf.probabilities(im)
        state, top3 = vision.decide(probs, clf.card.classes, clf.card.thresholds, crop_hint, leaf,
                                    self.s.gate_min_leaf_score)
        if top3:
            metrics.model_confidence(SERVICE, MODEL, version, top3[0][1])
        return {"state": state, "top3": top3, "quality": q}

    async def recover(self, session: AsyncSession) -> list[str]:
        rows = (await session.execute(text(  # Q-DIS-002
            "SELECT id FROM diagnoses WHERE status IN ('QUEUED', 'PROCESSING') AND created_at < now() - "
            "make_interval(secs => :s) ORDER BY created_at FOR UPDATE SKIP LOCKED LIMIT 100"),
            {"s": self.s.stuck_after_s})).scalars().all()
        return [str(r) for r in rows]

    # ------------------------------------------------------------------ reading (API-08-002, 003, gRPC)
    async def _row(self, session: AsyncSession, diagnosis_id: str, user_id: str | None = None):
        try:
            did = uuid.UUID(diagnosis_id)
        except ValueError as exc:
            raise AgnError("PLT_NOT_FOUND") from exc
        d = (await session.execute(text(
            "SELECT d.*, m.version AS model_version FROM diagnoses d LEFT JOIN model_versions m ON m.id = d.model_version_id "
            "WHERE d.id = :id"), {"id": did})).first()
        if d is None or (user_id is not None and str(d.user_id) != user_id):
            raise AgnError("PLT_NOT_FOUND")
        return d

    async def get(self, session: AsyncSession, diagnosis_id: str, user_id: str | None, language: str = "en",
                  with_guidance: bool = True) -> dict[str, Any]:
        d = await self._row(session, diagnosis_id, user_id)
        preds = (await session.execute(text(
            "SELECT p.class_code, p.probability, c.names FROM predictions p JOIN disease_classes c ON c.code = p.class_code "
            "WHERE p.diagnosis_id = :d ORDER BY p.rank"), {"d": d.id})).all()
        out = diagnosis_json(d)
        out["top3"] = [{"class_code": p.class_code, "probability": round(p.probability, 4),
                        "name": p.names.get(language) or p.names["en"]} for p in preds]
        if d.status == "REJECTED" and d.rejection_reason:
            out["retake_tip"] = RETAKE.get(d.rejection_reason)
        if d.status == "UNSURE":
            out["ask_expert"] = True  # FR-DIS-005: top-3, photo tips and the expert route
        if with_guidance and d.status in ("DIAGNOSED", "HEALTHY"):
            out["guidance"] = await self.guidance(d, preds, language)
        return out

    async def guidance(self, d, preds, language: str) -> dict[str, Any]:
        """FR-DIS-006: cited source passages for the class (no LLM), translated sentence by sentence. The classes are a
        fixed list, so each (class, language) is kept in Redis (RC-041) and warmed in the background."""
        if self.search is None:
            return {"available": False, "passages": []}
        key = f"agn:disease:guidance:v1:{d.status}:{d.top_class_code}:{language}"
        try:
            hit = await self.redis.get(key)
            if hit is not None:
                return json.loads(hit)
        except Exception:
            pass
        out = await self._guidance(d, preds, language)
        if out["available"] and out.get("notice") is None:  # never keep a fallback (untranslated) result
            try:
                await self.redis.set(key, json.dumps(out), ex=self.s.guidance_cache_ttl_s)
            except Exception:
                pass
        return out

    async def _guidance(self, d, preds, language: str) -> dict[str, Any]:
        crop = (d.top_class_code or "").split("__")[0].lower()
        name = preds[0].names["en"] if preds else crop
        try:
            if d.status == "DIAGNOSED":
                passages = await self.search(f"{name} symptoms management control", disease_code=d.top_class_code,
                                             crop_ids=None, top_k=self.s.guidance_passages)
            else:  # HEALTHY: prevention passages for the crop
                passages = await self.search(f"{crop} disease prevention good practices", disease_code=None,
                                             crop_ids=[crop], top_k=self.s.guidance_passages)
        except AgnError:
            record_fallback("disease-service", "knowledge-service", "Search")  # diagnosis without guidance
            return {"available": False, "passages": []}
        notice = None
        if language != "en" and self.translate is not None:
            for p in passages:
                if p["language"] == language:
                    continue
                try:
                    p["text"] = await self.translate(p["text"], p["language"], language)
                    p["translated"] = True
                except AgnError:
                    record_fallback("disease-service", "speech-language-service", "Translate")
                    notice = "translation_unavailable"  # original text shown with a notice (AGN-DOC-15 §9)
        return {"available": bool(passages), "passages": passages, "notice": notice}

    def prefetch_audio(self, result: dict[str, Any], language: str) -> None:
        """RC-041: start the first spoken chunk while the farmer reads the diagnosis, so Listen starts at once. The
        speech service keys recordings by text, so every farmer with the same class and language shares it."""
        passages = (result.get("guidance") or {}).get("passages") or []
        if passages and self.synthesize is not None:
            async def go() -> None:
                try:
                    await self.synthesize(" ".join(p["text"] for p in passages), language, 0)
                except Exception as exc:  # the farmer can still press Listen; this only saves the wait
                    log.info("guidance_audio_prefetch_failed", error=repr(exc)[:200])
            start_detached(go())

    async def warm_guidance(self, session_maker, languages: tuple[str, ...] = ("en", "hi", "kn", "te", "ta")) -> int:
        """RC-041: guidance for every known class (and healthy-crop prevention) in every language, ahead of time."""
        from types import SimpleNamespace
        async with session_maker() as session:
            classes = (await session.execute(text("SELECT code, names, is_healthy FROM disease_classes"))).all()
        n = 0
        for c in classes:
            d = SimpleNamespace(status="HEALTHY" if c.is_healthy else "DIAGNOSED", top_class_code=c.code)
            for lang in languages:
                out = await self.guidance(d, [SimpleNamespace(names=c.names)], lang)
                n += bool(out["available"])
                await asyncio.sleep(0.5)  # background work: leave room for live requests
        return n

    async def guidance_audio(self, session: AsyncSession, diagnosis_id: str, user_id: str, language: str,
                             part: int = 0) -> dict:
        result = await self.get(session, diagnosis_id, user_id, language)
        passages = (result.get("guidance") or {}).get("passages") or []
        if not passages or self.synthesize is None:
            raise AgnError("PLT_SERVICE_UNAVAILABLE", "Spoken guidance is unavailable right now.")
        # one short chunk at a time; `parts` tells the client how many to play (AGN-DOC-15 §8, RC-035)
        return await self.synthesize(" ".join(p["text"] for p in passages), language, part)

    async def history(self, session: AsyncSession, user_id: str, limit: int, cursor: dict | None) -> dict[str, Any]:
        params: dict[str, Any] = {"u": uuid.UUID(user_id), "n": limit + 1}
        cond = ""
        if cursor:
            cond = " AND (d.created_at, d.id) < (CAST(:t AS timestamptz), CAST(:id AS uuid))"
            try:
                params.update(t=datetime.fromisoformat(cursor["t"]), id=uuid.UUID(cursor["id"]))
            except (KeyError, ValueError) as exc:
                raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "cursor", "reason": "INVALID"}]) from exc
        rows = (await session.execute(text(  # Q-DIS-001
            "SELECT d.*, m.version AS model_version FROM diagnoses d LEFT JOIN model_versions m ON m.id = d.model_version_id "
            f"WHERE d.user_id = :u{cond} "
            "ORDER BY d.created_at DESC, d.id DESC LIMIT :n"), params)).all()
        more = len(rows) > limit
        rows = rows[:limit]
        nxt = encode_cursor({"t": rows[-1].created_at.isoformat(), "id": str(rows[-1].id)}) if more else None
        return {"items": [diagnosis_json(r) for r in rows], "next_cursor": nxt}

    # ------------------------------------------------------------------ feedback, consent, deletion
    async def label(self, session: AsyncSession, user_id: str, roles: list[str], diagnosis_id: str, class_code: str,
                    note: str | None) -> dict[str, Any]:
        d = await self._row(session, diagnosis_id)
        expert = "expert" in roles
        if not expert and str(d.user_id) != user_id:
            raise AgnError("PLT_NOT_FOUND")  # farmers see and label only their own diagnoses (AGN-DOC-20 §5.2)
        if (await session.execute(text("SELECT 1 FROM disease_classes WHERE code = :c"), {"c": class_code})).first() is None:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "class_code", "reason": "UNKNOWN"}])
        lid = uuid7()
        await session.execute(text(
            "INSERT INTO labels (id, diagnosis_id, labeller_id, labeller_role, class_code, note) VALUES (:id, :d, :u, "
            "CAST(:r AS labeller_role), :c, :n)"),
            {"id": lid, "d": d.id, "u": uuid.UUID(user_id), "r": "EXPERT" if expert else "FARMER", "c": class_code,
             "n": note})
        return {"label_id": str(lid), "labeller_role": "expert" if expert else "farmer", "class_code": class_code}

    async def set_consent(self, session: AsyncSession, user_id: str, consented: bool) -> dict[str, Any]:
        await session.execute(text(
            "INSERT INTO training_consents (user_id, consented) VALUES (:u, :c) ON CONFLICT (user_id) DO UPDATE SET "
            "consented = EXCLUDED.consented"), {"u": uuid.UUID(user_id), "c": consented})
        return {"consented": consented}

    async def delete(self, session: AsyncSession, user_id: str, diagnosis_id: str) -> None:
        d = await self._row(session, diagnosis_id, user_id)
        await session.execute(text("DELETE FROM diagnoses WHERE id = :id"), {"id": d.id})

    async def on_user_deleted(self, session: AsyncSession, user_id: str) -> None:
        uid = uuid.UUID(user_id)
        await session.execute(text("DELETE FROM diagnoses WHERE user_id = :u"), {"u": uid})
        await session.execute(text("DELETE FROM training_consents WHERE user_id = :u"), {"u": uid})

    async def training_export(self, session: AsyncSession) -> list[dict[str, str]]:
        rows = (await session.execute(text(  # Q-DIS-005
            "SELECT d.media_id, l.class_code FROM labels l JOIN diagnoses d ON d.id = l.diagnosis_id "
            "JOIN training_consents c ON c.user_id = d.user_id AND c.consented WHERE l.labeller_role = 'EXPERT'"))).all()
        return [{"media_id": str(r.media_id), "class_code": r.class_code} for r in rows]


def diagnosis_json(d) -> dict[str, Any]:
    return {"diagnosis_id": str(d.id), "status": d.status.lower(), "crop_hint": d.crop_hint,
            "media_id": str(d.media_id),  # FR-DIS-007: the history shows the image
            "top_class": d.top_class_code, "confidence": round(d.top_probability, 4) if d.top_probability else None,
            "rejection_reason": d.rejection_reason, "quality": d.quality,
            "model_version": f"{MODEL}@{d.model_version}" if d.model_version else None,
            "created_at": iso(d.created_at), "processed_at": iso(d.processed_at), "user_id": str(d.user_id)}

"""assistant-service domain logic (AGN-DOC-14, BR-AST-001 … 006, Q-AST-001 … 004): sessions, the ask flow that runs
the LangGraph workflow and streams SSE events (AGN-DOC-06 §6.1), turn persistence, ratings, expert review and
corrections, spoken answers and retention."""
import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from agn_common import metrics
from agn_common.errors import AgnError
from agn_common.logging import get_logger
from agn_common.resilience import start_detached
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import graph as G
from app.settings import AssistantSettings

log = get_logger(__name__)
LANGS = ("en", "hi", "kn", "te", "ta")

IST = ZoneInfo("Asia/Kolkata")


def season_of(day: date) -> str:
    """Indian cropping season of a date: kharif June–October, rabi November–March, zaid April–May."""
    return "kharif" if 6 <= day.month <= 10 else "zaid" if day.month in (4, 5) else "rabi"

DETECT_MIN = 0.80  # BR-VOX-003: below this the profile (session) language is used


def iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z") if dt else None


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class AssistantService:
    def __init__(self, s: AssistantSettings, maker: async_sessionmaker, redis, clients) -> None:
        self.s, self.maker, self.redis, self.clients = s, maker, redis, clients
        self.graph = G.build(s.regen_max)
        self.tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ sessions (API-04-001 … 004)
    async def create_session(self, session: AsyncSession, user_id: str, language: str | None) -> dict:
        if language is None:
            language = ((await self.clients.profile_of(user_id)).get("language") or "en").lower()
            language = language if language in LANGS else "en"
        sid = uuid.uuid4()
        row = (await session.execute(text(
            "INSERT INTO sessions (id, user_id, language, last_active_at) VALUES (:i, :u, CAST(:l AS language), now()) "
            "RETURNING created_at"), {"i": sid, "u": uuid.UUID(user_id), "l": language.upper()})).one()
        return {"session_id": str(sid), "language": language, "title": None, "created_at": iso(row.created_at)}

    async def owned(self, session: AsyncSession, session_id: str, user_id: str):
        try:
            sid = uuid.UUID(session_id)
        except ValueError:
            raise AgnError("PLT_NOT_FOUND") from None
        row = (await session.execute(text("SELECT * FROM sessions WHERE id = :i"), {"i": sid})).first()
        if row is None or str(row.user_id) != user_id:
            raise AgnError("PLT_NOT_FOUND", "Session not found.")
        return row

    async def list_sessions(self, session: AsyncSession, user_id: str, limit: int = 50) -> list[dict]:
        rows = await session.execute(text(
            "SELECT s.*, (SELECT count(*) FROM turns t WHERE t.session_id = s.id) AS turns FROM sessions s "
            "WHERE user_id = :u ORDER BY last_active_at DESC LIMIT :n"), {"u": uuid.UUID(user_id), "n": limit})
        return [{"session_id": str(r.id), "language": r.language.lower(), "title": r.title, "turns": r.turns,
                 "last_active_at": iso(r.last_active_at), "created_at": iso(r.created_at)} for r in rows]

    async def get_session(self, session: AsyncSession, session_id: str, user_id: str) -> dict:
        s = await self.owned(session, session_id, user_id)
        turns = list(await session.execute(text(
            "SELECT t.*, r.helpful FROM turns t LEFT JOIN ratings r ON r.turn_id = t.id WHERE t.session_id = :i "
            "ORDER BY seq"), {"i": s.id}))
        cites: dict[uuid.UUID, list[dict]] = {}
        if turns:
            for c in await session.execute(text(
                    "SELECT * FROM citations WHERE turn_id = ANY(:ids) ORDER BY turn_id, idx"),
                    {"ids": [t.id for t in turns]}):
                cites.setdefault(c.turn_id, []).append({"index": c.idx, "document_id": str(c.document_id),
                                                        "chunk_id": str(c.chunk_id), "title": c.title,
                                                        "publisher": c.publisher, "section": c.section})
        return {"session_id": str(s.id), "language": s.language.lower(), "title": s.title,
                "last_active_at": iso(s.last_active_at), "created_at": iso(s.created_at),
                "turns": [{"turn_id": str(t.id), "seq": t.seq, "input_mode": t.input_mode.lower(),
                           "question": t.question_text, "language": t.question_language.lower(),
                           "transcript_confidence": t.transcript_confidence, "answer": t.answer_text,
                           "outcome": t.outcome.lower(), "model_version": t.model_version, "latency_ms": t.latency_ms,
                           "rating": None if t.helpful is None else ("helpful" if t.helpful else "not_helpful"),
                           "citations": cites.get(t.id, []), "created_at": iso(t.created_at)} for t in turns]}

    async def delete_session(self, session: AsyncSession, session_id: str, user_id: str) -> None:
        s = await self.owned(session, session_id, user_id)
        await session.execute(text("DELETE FROM sessions WHERE id = :i"), {"i": s.id})

    # ------------------------------------------------------------------ rate limit (BR-AST-006)
    async def check_rate(self, user_id: str) -> None:
        now = int(time.time())
        windows = (("h", 3600, self.s.rate_per_hour), ("d", 86400, self.s.rate_per_day))
        try:
            for name, size, limit in windows:
                key = f"agn:ast:rate:{name}:{user_id}:{now // size}"
                n = await self.redis.incr(key)
                if n == 1:
                    await self.redis.expire(key, size + 60)
                if n > limit:
                    retry = size - now % size
                    raise AgnError("AST_RATE_LIMITED", f"You can ask {limit} questions per "
                                   f"{'hour' if name == 'h' else 'day'}. Please try again later.", http_status=429,
                                   rule="BR-AST-006", headers={"Retry-After": str(retry)})
        except AgnError:
            raise
        except Exception as exc:  # the limiter fails open on a Redis outage (gateway limits still apply)
            log.warning("rate_limit_unavailable", error=repr(exc))

    # ------------------------------------------------------------------ ask (API-04-005)
    async def prepare(self, session: AsyncSession, session_id: str, user_id: str, text_q: str | None,
                      media_id: str | None, language: str | None, confirmed: bool) -> dict:
        """Everything that can fail with an HTTP error happens before the stream starts."""
        await self.check_rate(user_id)
        s = await self.owned(session, session_id, user_id)
        session_lang = s.language.lower()
        req: dict[str, Any] = {"session_id": s.id, "user_id": user_id, "confirmed": confirmed, "audio_media_id": None,
                               "transcript_confidence": None}
        if media_id:  # FR-VOX-001, 002
            try:
                t = await self.clients.transcribe(media_id, language or session_lang)
            except G.Unavailable as exc:
                raise AgnError("PLT_SERVICE_UNAVAILABLE", "Voice input is unavailable right now; please type your "
                               "question.") from exc
            if not t["text"].strip():
                raise AgnError("VOX_AUDIO_INVALID", "No speech was heard in the recording.", rule="BR-VOX-001")
            lang = t["language"] if t["language"] in LANGS else session_lang
            req.update(question=t["text"].strip(), language=lang, input_mode="VOICE", audio_media_id=media_id,
                       transcript_confidence=round(float(t["confidence"]), 3))
        else:
            q = (text_q or "").strip()
            lang = language
            if lang is None:
                try:
                    detected, prob = await self.clients.detect_language(q)
                    lang = detected if detected in LANGS and prob >= DETECT_MIN else session_lang
                except G.Unavailable:
                    lang = session_lang
            req.update(question=q, language=lang, input_mode="TEXT")
        hist = list(await session.execute(text(  # Q-AST-001
            "SELECT seq, question_text, answer_text FROM turns WHERE session_id = :i ORDER BY seq DESC LIMIT :n"),
            {"i": s.id, "n": self.s.context_turns}))
        req["history"] = [{"question": h.question_text, "answer": h.answer_text} for h in reversed(hist)]
        # AGN-DOC-14 §5.1: crops, district, state and the current cropping season (FR-AST-006)
        req["profile"] = await self.clients.profile_of(user_id) | {"season": season_of(datetime.now(IST).date())}
        return req

    async def ask(self, req: dict) -> AsyncIterator[str]:
        """Runs the graph in a task that outlives a disconnected client (the turn is still stored) and relays its
        events as SSE."""
        queue: asyncio.Queue[tuple[str, dict] | None] = asyncio.Queue()
        task = asyncio.create_task(self._run(req, queue))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        while (item := await queue.get()) is not None:
            yield sse(*item)

    async def _run(self, req: dict, queue: asyncio.Queue) -> None:
        t0 = time.perf_counter()
        turn_id = uuid.uuid4()

        first = True
        first_ms: int | None = None

        async def emit(event: str, data: dict) -> None:
            nonlocal first, first_ms
            if event in ("token", "fallback") and first:  # the first words the farmer sees, answer or fallback
                first = False
                first_ms = int((time.perf_counter() - t0) * 1000)
                if event == "token":
                    metrics.ASSISTANT_FIRST_TOKEN.labels(req["language"]).observe(time.perf_counter() - t0)
            await queue.put((event, data))

        try:
            needs = (req["input_mode"] == "VOICE" and not req["confirmed"]
                     and (req["transcript_confidence"] or 1.0) < self.s.stt_min)
            meta = {"turn_id": str(turn_id), "language": req["language"], "needs_confirmation": needs}
            if req["input_mode"] == "VOICE":
                meta.update(transcript=req["question"], transcript_confidence=req["transcript_confidence"])
            await emit("meta", meta)
            deps = G.Deps(self.clients, self.s, emit)
            state = await self.graph.ainvoke(
                {k: req[k] for k in ("user_id", "question", "language", "input_mode", "transcript_confidence",
                                     "confirmed", "history", "profile")},
                config={"configurable": {"deps": deps}, "recursion_limit": 40})
            if state.get("outcome") == "NEEDS_CONFIRMATION":
                return  # not persisted (AGN-DOC-14 §5.1); the client asks again with the confirmed text
            latency = int((time.perf_counter() - t0) * 1000)
            model_version = getattr(self.clients, "llm_model_version", None) if state.get("kept") else None
            await self.persist(turn_id, req, state, model_version, latency)
            if state.get("outcome") == "FAILED":
                await emit("error", {"error": {"code": "PLT_SERVICE_UNAVAILABLE",
                                               "message": "The knowledge service is unavailable. Please try again."}})
            else:
                metrics.ASSISTANT_ANSWER.labels(req["language"]).observe(time.perf_counter() - t0)
                await emit("done", {"turn_id": str(turn_id), "model_version": model_version,
                                    "citations_count": len(state.get("citations") or []), "outcome": state["outcome"].lower(),
                                    "audio_url": f"/api/v1/assistant/turns/{turn_id}/audio",
                                    # RC-050: measured here, where the stream is written, for tests/load/bench.js
                                    "timings": {"first_text_ms": first_ms, "total_ms": latency,
                                                **(state.get("timings") or {})}})
                answer = " ".join(state.get("answer") or [])
                # asked by voice: likely listened to (FR-VOX-004); a fast voice: cheap enough for every answer (RC-047)
                if answer and (req.get("input_mode") == "VOICE"
                               or req["language"].lower() in self.s.audio_prepare_languages):
                    start_detached(self._prepare_audio(turn_id, answer, req["language"]))
            metrics.ASSISTANT_ANSWERS.labels(state["outcome"], req["language"]).inc()
            log.info("turn_done", turn_id=str(turn_id), outcome=state.get("outcome"), route=state.get("route"),
                     latency_ms=latency, calls=state.get("calls"))
        except Exception as exc:
            log.error("turn_failed", turn_id=str(turn_id), error=repr(exc))
            await emit("error", {"error": {"code": "PLT_INTERNAL", "message": "Something went wrong. Please try again."}})
        finally:
            await queue.put(None)

    async def persist(self, turn_id: uuid.UUID, req: dict, state: dict, model_version: str | None, latency: int) -> None:
        answer = " ".join(state.get("answer") or []) or None
        async with self.maker() as session, session.begin():
            await session.execute(text(  # Q-AST-002
                "INSERT INTO turns (id, session_id, seq, input_mode, question_text, question_language, audio_media_id, "
                "transcript_confidence, answer_text, outcome, model_version, latency_ms) "
                "SELECT :id, :s, coalesce(max(seq), 0) + 1, CAST(:m AS input_mode), :q, CAST(:l AS language), :a, :c, "
                ":ans, CAST(:o AS turn_outcome), :mv, :lat FROM turns WHERE session_id = :s"),
                {"id": turn_id, "s": req["session_id"], "m": req["input_mode"], "q": req["question"],
                 "l": req["language"].upper(), "a": uuid.UUID(req["audio_media_id"]) if req["audio_media_id"] else None,
                 "c": req["transcript_confidence"], "ans": answer, "o": state["outcome"], "mv": model_version,
                 "lat": latency})
            for c in state.get("citations") or []:
                if not c.get("document_id"):
                    continue  # tool citations live in tool_calls
                p = next(p for i, p in enumerate(state["passages"], 1) if i == c["index"])
                await session.execute(text(
                    "INSERT INTO citations (turn_id, idx, document_id, chunk_id, title, publisher, section) "
                    "VALUES (:t, :i, :d, :c, :ti, :p, :se)"),
                    {"t": turn_id, "i": c["index"], "d": uuid.UUID(p["document_id"]), "c": uuid.UUID(p["chunk_id"]),
                     "ti": p["title"], "p": p["publisher"], "se": p["section"] or None})
            for tc in state.get("tool_calls") or []:
                await session.execute(text(
                    "INSERT INTO tool_calls (id, turn_id, tool, arguments, result, status, latency_ms) VALUES "
                    "(:i, :t, :n, CAST(:a AS jsonb), CAST(:r AS jsonb), :st, :lat)"),
                    {"i": uuid.uuid4(), "t": turn_id, "n": tc["tool"], "a": json.dumps(tc["arguments"]),
                     "r": json.dumps(tc["result"]) if tc["result"] is not None else None, "st": tc["status"],
                     "lat": tc["latency_ms"]})
            await session.execute(text(
                "UPDATE sessions SET last_active_at = now(), title = coalesce(title, :t) WHERE id = :s"),
                {"s": req["session_id"], "t": req["question"][:120]})

    # ------------------------------------------------------------------ spoken answer (API-04-006)
    async def audio(self, session: AsyncSession, turn_id: str, user_id: str, part: int = 0) -> dict:
        t = await self.owned_turn(session, turn_id, user_id)
        if not t.answer_text:
            raise AgnError("PLT_NOT_FOUND", "This turn has no answer to read aloud.")
        # Not cached here: the answer carries a signed URL that expires (AGN-DOC-20). speech-language-service caches
        # the recording itself by its text, so asking again is quick and always returns a fresh URL (RC-035).
        try:
            out = await self.clients.synthesize(t.answer_text, t.question_language.lower(), part)
        except G.Unavailable as exc:
            raise AgnError("PLT_SERVICE_UNAVAILABLE", "Spoken answers are unavailable right now.") from exc
        return {"turn_id": str(t.id), **out}

    async def _prepare_audio(self, turn_id: uuid.UUID, answer: str, language: str) -> None:
        """Start the spoken answer as soon as a voice question is answered (RC-035): its first chunk is often ready
        before the farmer taps Listen, and speech-language-service reads ahead through the rest. Best effort."""
        try:
            await self.clients.synthesize(answer, language.lower(), 0)  # cached by speech-language-service
        except Exception as exc:  # noqa: BLE001 - the Listen request will try again and report it
            log.info("audio_prepare_failed", turn_id=str(turn_id), error=type(exc).__name__)

    async def prerecord(self, stop: asyncio.Event, keys: tuple[str, ...] = G.PRERECORD) -> int:
        """RC-047: speak each fixed message once in every language, every part of it, so Listen on a fallback is a
        cache hit. The text is localised exactly as an answer is (the same cached translation), so the recording's
        cache key matches. A part that is still being made (a slow voice, a model loading) is asked for again."""
        done = 0
        for language in self.s.audio_prerecord_languages:
            for key in keys:
                if stop.is_set():
                    return done
                try:
                    text = G.MESSAGES[key] if language == "en" else await self.clients.translate(
                        G.MESSAGES[key], "en", language)
                except Exception as exc:  # noqa: BLE001 - translation not up yet: this message is spoken on demand
                    log.info("prerecord_skipped", language=language, key=key, error=type(exc).__name__)
                    continue
                part, parts = 0, 1
                while part < parts and not stop.is_set():
                    for _attempt in range(12):
                        try:
                            parts = (await self.clients.synthesize(text, language, part))["parts"] or 1
                            break
                        except Exception:  # noqa: BLE001 - still being made: the speech service finishes it anyway
                            try:
                                await asyncio.wait_for(stop.wait(), timeout=10)
                                return done
                            except TimeoutError:
                                pass
                    part += 1
                done += 1
        log.info("prerecorded", messages=done)
        return done

    async def owned_turn(self, session: AsyncSession, turn_id: str, user_id: str):
        try:
            tid = uuid.UUID(turn_id)
        except ValueError:
            raise AgnError("PLT_NOT_FOUND") from None
        t = (await session.execute(text(
            "SELECT t.*, s.user_id FROM turns t JOIN sessions s ON s.id = t.session_id WHERE t.id = :i"),
            {"i": tid})).first()
        if t is None or str(t.user_id) != user_id:
            raise AgnError("PLT_NOT_FOUND", "Answer not found.")
        return t

    # ------------------------------------------------------------------ feedback and review (FR-AST-010, 012)
    async def rate(self, session: AsyncSession, turn_id: str, user_id: str, helpful: bool, reason: str | None) -> None:
        t = await self.owned_turn(session, turn_id, user_id)
        await session.execute(text(
            "INSERT INTO ratings (turn_id, user_id, helpful, reason) VALUES (:t, :u, :h, :r) ON CONFLICT (turn_id) "
            "DO UPDATE SET helpful = EXCLUDED.helpful, reason = EXCLUDED.reason, created_at = now()"),
            {"t": t.id, "u": uuid.UUID(user_id), "h": helpful, "r": reason})

    async def low_rated(self, session: AsyncSession) -> list[dict]:
        rows = await session.execute(text(  # Q-AST-003
            "SELECT r.turn_id, t.question_text, t.answer_text, r.reason, t.outcome, t.question_language, r.created_at "
            "FROM ratings r JOIN turns t ON t.id = r.turn_id WHERE r.helpful = false ORDER BY r.created_at DESC LIMIT 50"))
        return [{"turn_id": str(r.turn_id), "question": r.question_text, "answer": r.answer_text, "reason": r.reason,
                 "outcome": r.outcome.lower(), "language": r.question_language.lower(), "rated_at": iso(r.created_at)}
                for r in rows]

    async def correct(self, session: AsyncSession, expert_id: str, turn_id: str, note: str,
                      references: str | None) -> dict:
        exists = (await session.execute(text("SELECT 1 FROM turns WHERE id = :i"), {"i": uuid.UUID(turn_id)})).first()
        if not exists:
            raise AgnError("PLT_NOT_FOUND", "Answer not found.")
        cid = uuid.uuid4()
        await session.execute(text(
            "INSERT INTO expert_corrections (id, turn_id, expert_id, note, source_references) VALUES (:i, :t, :e, :n, :r)"),
            {"i": cid, "t": uuid.UUID(turn_id), "e": uuid.UUID(expert_id), "n": note, "r": references})
        return {"correction_id": str(cid), "turn_id": turn_id, "status": "pending"}

    # ------------------------------------------------------------------ retention (BR-AST-004)
    async def purge(self, session: AsyncSession) -> int:
        r = await session.execute(text(  # Q-AST-004
            "DELETE FROM sessions WHERE last_active_at < now() - make_interval(days => :d)"),
            {"d": self.s.session_retention_days})
        return r.rowcount or 0

    async def on_user_deleted(self, session: AsyncSession, envelope: dict) -> None:
        await session.execute(text("DELETE FROM sessions WHERE user_id = :u"),
                              {"u": uuid.UUID(envelope["data"]["user_id"])})

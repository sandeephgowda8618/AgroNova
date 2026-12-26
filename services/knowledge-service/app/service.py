"""knowledge-service: corpus admission (BR-AST-005), ingestion and indexing (AGN-DOC-14 §3), hybrid retrieval
with reciprocal rank fusion and reranking (§4, Q-AST-005 … 008), blue/green index versions."""
import asyncio
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Any

import numpy as np
from agn_common import metrics
from agn_common.errors import AgnError
from agn_common.ids import uuid7
from agn_common.logging import get_logger
from agn_common.outbox import add_event
from agn_common.pagination import encode_cursor
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app import text as tx
from app.glossary import GLOSSARY
from app.models import Embedder, Reranker
from app.settings import KnowledgeSettings

SERVICE = "knowledge-service"
LANGS = ("en", "hi", "kn", "te", "ta")
log = get_logger(__name__)

# BR-AST-005 approved publishers: Ministry of Agriculture and Farmers Welfare, ICAR and its institutes, state
# agricultural universities, KVKs, state agriculture and horticulture departments.
APPROVED_PUBLISHER = re.compile(
    r"(?i)ministry of agriculture|\bmoa&?fw\b|\bicar\b|indian council of agricultural research|\biari\b|\biihr\b"
    r"|\bnrri\b|\biiwbr\b|\bcpri\b|\biimr\b|\bnchm?\b|agricultural university|university of agricultural sciences"
    r"|\bsau\b|\btnau\b|\bpau\b|\buas\b|\bpjtsau\b|\bangrau\b|krishi vigyan kendra|\bkvk\b"
    r"|(department|directorate|dept\.?) of (agriculture|horticulture)|(agriculture|horticulture) department")
# Licences that do not permit this use (ADR-018 rules applied to documents).
FORBIDDEN_LICENCE = re.compile(r"(?i)\bnc\b|non-?commercial|research[- ]only|all rights reserved|unknown|^\s*$")
MediaFetcher = Callable[[str], Awaitable[tuple[bytes, str]]]


def iso(v) -> str | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return v.isoformat()


def vec(v: np.ndarray) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v.tolist()) + "]"


STOPWORDS = frozenset(
    "a an and are as at be by can do does for from how i in is it my of on or should the to what when where which "
    "who why will with you your me we our give get use much many any some this that".split())


def lexical_query(q: str) -> str:
    """RC-049: any meaningful word of the question, for to_tsquery. plainto_tsquery joined every word with AND, so a
    passage had to contain "how", "do" and "control" as well: the maize rust row ("Rust: Puccinia sorghi … spray
    kresoxim-methyl") never matched, and the keyword list contributed almost nothing to the fusion."""
    return " | ".join(w for w in words_of(q) if len(w) > 1 and w not in STOPWORDS)


def words_of(q: str) -> list[str]:
    """Lower-case words in any script, split at spaces and punctuation (Kannada vowel signs are not \\w)."""
    return list(dict.fromkeys(re.findall(r"[^\s.,;:!?\"'()\[\]{}|&<>*\\/=+@#%^~`-]+", q.lower())))


GENERIC = STOPWORDS | frozenset(
    "control manage management treat treatment disease diseases pest pests insect insects spray apply prevent cure "
    "recommended dose dosage best crop crops plant plants field remedy medicine".split())


CROP_PART = re.compile(r"[^>]*\([A-Z][a-z]+ [a-z][^)]*\)\s*;\s*[A-Z][a-z]+aceae")


def other_crop_section(section: str, crops: list[str]) -> bool:
    """RC-049: the passage sits under a crop heading ("Garlic (Allium sativum); Alliaceae") that names none of the
    crops asked about. The onion chapter holds garlic too, and "onion spacing" was answered with garlic cloves."""
    m = CROP_PART.search(section or "")
    return bool(crops) and m is not None and not any(c.lower() in m.group(0).lower() for c in crops)


def row_names_asked(question: str, passage: str, crops: list[str]) -> bool:
    """RC-049: a table row whose first cell (the pest or disease) names the specific thing asked about. MDL-03 scored
    "Rust: Puccinia sorghi | spray kresoxim-methyl …" 0.07-0.12 for "How do I control rust in maize?" (fp32 alike),
    under the gate, because the guide's row is terse. Generic words and crop names never count."""
    if " | " not in passage or "\n" in passage.strip():
        return False
    name = set(words_of(passage.split(" | ", 1)[0]))
    asked = {w for w in words_of(question) if len(w) >= 4 and w not in GENERIC and w not in crops}
    return bool(name & asked)


class KnowledgeService:
    def __init__(self, settings: KnowledgeSettings, embedder: Embedder, reranker: Reranker,
                 fetch_media: MediaFetcher | None = None, ranker: Reranker | None = None) -> None:
        self.s, self.embedder, self.reranker, self.fetch_media = settings, embedder, reranker, fetch_media
        self.ranker = ranker  # RC-014 first stage; None → MDL-03 scores every candidate

    # ------------------------------------------------------------------ index versions
    async def ensure_active_version(self, session: AsyncSession) -> uuid.UUID:
        row = (await session.execute(text("SELECT id FROM index_versions WHERE status = 'ACTIVE'"))).scalar()
        if row:
            return row
        vid = uuid7()
        await session.execute(text(
            "INSERT INTO index_versions (id, embedding_model, embedding_dim, reranker_model, status, activated_at) "
            "VALUES (:id, :e, 1024, :r, 'ACTIVE', now())"),
            {"id": vid, "e": self.embedder.model_version, "r": self.reranker.model_version})
        return vid

    async def version_number(self, session: AsyncSession, vid: uuid.UUID) -> int:
        """RC-013: contracts carry index_version as an integer; it is the version's ordinal by creation."""
        return (await session.execute(text(
            "SELECT count(*) FROM index_versions WHERE created_at <= (SELECT created_at FROM index_versions "
            "WHERE id = :v)"), {"v": vid})).scalar()

    async def _target_versions(self, session: AsyncSession) -> list[uuid.UUID]:
        """New documents go into the active version and any version being built (blue/green)."""
        await self.ensure_active_version(session)
        return list((await session.execute(text(
            "SELECT id FROM index_versions WHERE status IN ('ACTIVE', 'BUILDING') ORDER BY created_at"))).scalars())

    # ------------------------------------------------------------------ admission (API-05-001, BR-AST-005)
    async def add_document(self, session: AsyncSession, actor_id: str, body: dict[str, Any]) -> dict[str, Any]:
        reasons = []
        test_ok = self.s.environment != "production" and body["publisher"] in self.s.test_publishers
        if not (APPROVED_PUBLISHER.search(body["publisher"]) or test_ok):
            reasons.append({"field": "publisher", "reason": "PUBLISHER_NOT_APPROVED"})
        if FORBIDDEN_LICENCE.search(body.get("licence") or ""):
            reasons.append({"field": "licence", "reason": "LICENCE_NOT_PERMITTED"})
        if body["language"] not in LANGS:
            reasons.append({"field": "language", "reason": "UNSUPPORTED"})
        if not body.get("crop_ids"):
            reasons.append({"field": "crop_ids", "reason": "REQUIRED"})
        pub: date = body["publication_date"]
        if pub > date.today():
            reasons.append({"field": "publication_date", "reason": "IN_FUTURE"})
        if reasons:
            raise AgnError("AST_DOCUMENT_REJECTED", "This document cannot be added to the knowledge base.",
                           rule="BR-AST-005", details=reasons)
        age_years = (date.today() - pub).days / 365.25
        did = uuid7()
        await session.execute(text(
            "INSERT INTO documents (id, title, publisher, source_url, language, crop_codes, disease_codes, "
            "publication_date, licence, media_id, needs_review) VALUES (:id, :t, :p, :u, CAST(:l AS language), :c, :d, "
            ":pd, :lic, :m, :nr)"),
            {"id": did, "t": body["title"], "p": body["publisher"], "u": body.get("source_url"),
             "l": body["language"].upper(), "c": sorted(set(body["crop_ids"])),
             "d": sorted(set(body.get("disease_codes") or [])), "pd": pub, "lic": body["licence"],
             "m": uuid.UUID(body["media_id"]), "nr": age_years > self.s.review_age_years})
        await add_event(session, "knowledge.document.added.v1", SERVICE, str(did), {
            "document_id": str(did), "media_id": body["media_id"], "language": body["language"],
            "crop_ids": sorted(set(body["crop_ids"])), "publisher": body["publisher"]})
        await self._audit(session, actor_id, "knowledge.document.add", str(did))
        return await self.get(session, str(did))

    async def _audit(self, session: AsyncSession, actor_id: str, action: str, target_id: str,
                     reason: str | None = None) -> None:
        data = {"actor_id": actor_id, "actor_role": "admin", "action": action, "target_type": "knowledge_document",
                "target_id": target_id, "outcome": "success", "occurred_at": iso(datetime.now(UTC))}
        if reason:
            data["reason"] = reason
        await add_event(session, "platform.audit.recorded.v1", SERVICE, actor_id, data)

    # ------------------------------------------------------------------ ingestion worker (ST-07)
    async def index_document(self, session: AsyncSession, document_id: str) -> None:
        did = uuid.UUID(document_id)
        doc = (await session.execute(text("SELECT * FROM documents WHERE id = :id FOR UPDATE"), {"id": did})).first()
        if doc is None or doc.status in ("INDEXED", "RETIRED"):
            return  # duplicate delivery or retired meanwhile
        if self.fetch_media is None:
            raise AgnError("PLT_SERVICE_UNAVAILABLE", "media-service client not configured")
        await session.execute(text("UPDATE documents SET status = 'INDEXING', error = NULL WHERE id = :id"), {"id": did})
        data, content_type = await self.fetch_media(str(doc.media_id))  # transient errors propagate → retried
        lang = doc.language.lower()
        try:
            chunks = await asyncio.to_thread(self._prepare, data, content_type, lang)
        except Exception as exc:
            log.warning("document_extract_failed", document_id=document_id, error=repr(exc))
            await session.execute(text("UPDATE documents SET status = 'FAILED', error = :e WHERE id = :id"),
                                  {"e": f"extract: {type(exc).__name__}", "id": did})
            return
        if not chunks:
            await session.execute(text("UPDATE documents SET status = 'FAILED', error = 'no text found' WHERE id = :id"),
                                  {"id": did})
            return
        crops, diseases = tx.tag(chunks, GLOSSARY)
        vectors = await asyncio.to_thread(self.embedder.embed, [c.text for c in chunks])
        versions = await self._target_versions(session)
        active = versions[0]
        kept = await self._dedupe(session, active, doc, chunks, vectors)
        for vid in versions:
            for c, v in kept:
                await session.execute(text(
                    "INSERT INTO chunks (id, document_id, index_version_id, seq, section, language, text, embedding, "
                    "token_count) VALUES (:id, :d, :v, :seq, :sec, CAST(:l AS language), :t, CAST(:e AS vector), :n)"),
                    {"id": uuid7(), "d": did, "v": vid, "seq": c.seq, "sec": c.section[:300] or None,
                     "l": c.language.upper(), "t": c.text, "e": vec(v), "n": c.token_count})
        await session.execute(text(
            "UPDATE documents SET status = 'INDEXED', crop_codes = ARRAY(SELECT DISTINCT unnest(crop_codes || "
            "CAST(:c AS varchar[])) ORDER BY 1), disease_codes = ARRAY(SELECT DISTINCT unnest(disease_codes || "
            "CAST(:dz AS varchar[])) ORDER BY 1) WHERE id = :id"), {"c": crops, "dz": diseases, "id": did})
        await add_event(session, "knowledge.document.indexed.v1", SERVICE, document_id, {
            "document_id": document_id, "index_version": await self.version_number(session, active),
            "chunk_count": len(kept)})
        log.info("document_indexed", document_id=document_id, chunks=len(kept), dropped=len(chunks) - len(kept))

    def _prepare(self, data: bytes, content_type: str, lang: str) -> list[tx.Chunk]:
        pages = tx.extract(data, content_type, lang, self.s.ocr_min_chars)
        secs = tx.sections(tx.clean(pages), lang)
        return tx.split(secs, self.embedder.count_tokens, self.s.chunk_tokens, self.s.chunk_overlap, self.s.chunk_min,
                        self.s.chunk_max)

    async def _dedupe(self, session: AsyncSession, vid: uuid.UUID, doc, chunks: list[tx.Chunk],
                      vectors: np.ndarray) -> list[tuple[tx.Chunk, np.ndarray]]:
        """MinHash Jaccard ≥ 0.9 against the nearest existing chunk; the newer document keeps the passage."""
        kept: list[tuple[tx.Chunk, np.ndarray]] = []
        seen: list[list[int]] = []
        for c, v in zip(chunks, vectors, strict=True):
            mh = tx.minhash(c.text)
            if any(tx.similarity(mh, s) >= self.s.dedupe_jaccard for s in seen):
                continue  # repeated within this document
            near = (await session.execute(text(
                "SELECT c.id, c.text, d.publication_date FROM chunks c JOIN documents d ON d.id = c.document_id "
                "WHERE c.index_version_id = :v AND d.status = 'INDEXED' AND d.id <> :doc "
                "ORDER BY c.embedding <=> CAST(:e AS vector) LIMIT 1"), {"v": vid, "doc": doc.id, "e": vec(v)})).first()
            if near and tx.similarity(mh, tx.minhash(near.text)) >= self.s.dedupe_jaccard:
                if near.publication_date >= doc.publication_date:
                    continue  # the existing passage is as new or newer
                await session.execute(text("DELETE FROM chunks WHERE document_id = (SELECT document_id FROM chunks "
                                           "WHERE id = :id) AND seq = (SELECT seq FROM chunks WHERE id = :id)"),
                                      {"id": near.id})
            seen.append(mh)
            kept.append((c, v))
        return kept

    # ------------------------------------------------------------------ retrieval (§4, Search)
    async def _has_language(self, session: AsyncSession, vid, language: str) -> bool:
        """Whether the active index holds passages in this language (kept 5 minutes per index version)."""
        if language == "en":
            return True
        cache = self.__dict__.setdefault("_lang_cache", {})
        hit = cache.get((vid, language))
        if hit and time.monotonic() - hit[1] < 300:
            return hit[0]
        found = bool((await session.execute(text(
            "SELECT EXISTS (SELECT 1 FROM chunks WHERE index_version_id = :v AND lower(language::text) = :l)"),
            {"v": vid, "l": language})).scalar())
        cache[(vid, language)] = (found, time.monotonic())
        return found

    async def search(self, session: AsyncSession, query: str, language: str = "en", original_query: str | None = None,
                     crop_ids: list[str] | None = None, disease_code: str | None = None,
                     top_k: int = 5) -> dict[str, Any]:
        q_en = query.strip()
        q_orig = (original_query or query).strip()
        if not q_en:
            raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "query", "reason": "REQUIRED"}])
        vid = await self.ensure_active_version(session)
        await session.execute(text(f"SET LOCAL hnsw.ef_search = {int(self.s.hnsw_ef_search)}"))
        await session.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        # RC-042: the question in the farmer's own words joins the dense search only when the index holds passages in
        # that language. Against English-only passages it lowered recall@1 (hi 0.93 → 0.83 fused, ta 0.87 → 0.80)
        queries = list(dict.fromkeys([q_en] + ([q_orig] if await self._has_language(session, vid, language) else [])))
        with metrics.model_call(SERVICE, *metrics.split_model(getattr(self.embedder, "version", "embedder"))):
            vectors = await asyncio.to_thread(self.embedder.embed, queries)
        cond = "d.status = 'INDEXED'"
        params: dict[str, Any] = {"v": vid, "n": self.s.candidates}
        if crop_ids:
            cond += " AND d.crop_codes && CAST(:crops AS varchar[])"
            params["crops"] = list(crop_ids)
        if disease_code:
            cond += " AND d.disease_codes @> ARRAY[CAST(:dz AS varchar)]"
            params["dz"] = disease_code
        lists: list[list[uuid.UUID]] = []
        for v in vectors:  # Q-AST-005 per query embedding
            lists.append(list((await session.execute(text(
                f"SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id WHERE c.index_version_id = :v "
                f"AND {cond} ORDER BY c.embedding <=> CAST(:e AS vector) LIMIT :n"), {**params, "e": vec(v)})).scalars()))
        if terms := lexical_query(q_en):  # Q-AST-006 with q_en
            lists.append(list((await session.execute(text(
                f"SELECT c.id FROM chunks c JOIN documents d ON d.id = c.document_id, to_tsquery('simple', :q) query "
                f"WHERE c.tsv @@ query AND c.index_version_id = :v AND {cond} ORDER BY ts_rank_cd(c.tsv, query) DESC "
                f"LIMIT :n"), {**params, "q": terms})).scalars()))
        fused: dict[uuid.UUID, float] = {}
        for ranked in lists:  # reciprocal rank fusion, k = 60 (Q-AST-007 pattern over three lists)
            for r, cid in enumerate(ranked, start=1):
                fused[cid] = fused.get(cid, 0.0) + 1.0 / (self.s.rrf_k + r)
        top = sorted(fused, key=fused.get, reverse=True)[:self.s.fused_keep]
        if not top:
            return {"passages": [], "index_version": await self.version_number(session, vid)}
        rows = {r.id: r for r in (await session.execute(text(
            "SELECT c.id, c.document_id, c.text, c.section, lower(c.language::text) AS language, d.title, d.publisher, "
            "d.crop_codes FROM chunks c JOIN documents d ON d.id = c.document_id WHERE c.id = ANY(:ids)"),
            {"ids": top})).all()}
        top = [cid for cid in top if cid in rows and not other_crop_section(rows[cid].section, list(crop_ids or []))]
        if self.s.row_name_score:  # RC-050: rows naming what was asked are scored even when fusion ranked them low
            named = [c for c in top if row_names_asked(q_en, rows[c].text, list(crop_ids or []))]
            top = named + [c for c in top if c not in named]
        top = top[:self.s.rerank_top]
        # RC-014: each passage is scored with the query in its own language (q_en for English passages, q_orig for
        # passages in the user's language); cross-lingual pairs score far lower on MDL-03 and would fail the gate.
        queries = [q_orig if rows[c].language == language else q_en for c in top]
        keep = max(1, min(top_k or 5, 30))
        scored = {c: self._scored_text(rows[c]) for c in top}
        if self.ranker is not None and len(top) > max(keep, self.s.verify_min):
            # RC-014 cascade: the fast ranker orders all candidates; MDL-03 re-scores the best ones, so every returned
            # rerank_score is on MDL-03's calibrated scale (the assistant's relevance gate depends on it).
            with metrics.model_call(SERVICE, *metrics.split_model(getattr(self.ranker, "version", "ranker"))):
                first = await asyncio.to_thread(self.ranker.score, queries, [scored[c] for c in top])
            best = sorted(range(len(top)), key=lambda i: first[i], reverse=True)[:max(keep, self.s.verify_min)]
            if self.s.row_name_score:  # a row naming what was asked always reaches MDL-03 (RC-050)
                best += [i for i, c in enumerate(top) if i not in best
                         and row_names_asked(q_en, rows[c].text, list(crop_ids or []))]
            top, queries = [top[i] for i in best], [queries[i] for i in best]
        with metrics.model_call(SERVICE, *metrics.split_model(getattr(self.reranker, "version", "reranker"))):
            scores = await asyncio.to_thread(self.reranker.score, queries, [scored[c] for c in top])
        floor = self.s.row_name_score
        scores = [max(sc, floor) if floor and row_names_asked(q_en, rows[c].text, list(crop_ids or [])) else sc
                  for c, sc in zip(top, scores, strict=True)]
        order = sorted(zip(top, scores, strict=True), key=lambda x: x[1], reverse=True)[:keep]
        return {"index_version": await self.version_number(session, vid), "passages": [
            {"chunk_id": str(cid), "document_id": str(rows[cid].document_id), "text": rows[cid].text,
             "title": rows[cid].title, "publisher": rows[cid].publisher, "section": rows[cid].section or "",
             "language": rows[cid].language, "crop_ids": list(rows[cid].crop_codes),
             "hybrid_score": round(fused[cid], 6), "rerank_score": round(score, 4)} for cid, score in order]}

    def _scored_text(self, row) -> str:
        """What the rankers read for a passage (RC-048): its document title and section, then the passage. The
        passage text returned to callers is unchanged."""
        if not self.s.rerank_context:
            return row.text
        head = " — ".join(x for x in (row.title, (row.section or "").strip()) if x)[: self.s.rerank_context_chars]
        return f"{head}\n{row.text}" if head else row.text

    # ------------------------------------------------------------------ documents (API-05-002 … 004, GetDocument)
    async def get(self, session: AsyncSession, document_id: str) -> dict[str, Any]:
        try:
            did = uuid.UUID(document_id)
        except ValueError as exc:
            raise AgnError("PLT_NOT_FOUND") from exc
        row = (await session.execute(text(
            "SELECT d.*, (SELECT count(*) FROM chunks c JOIN index_versions v ON v.id = c.index_version_id "
            "AND v.status = 'ACTIVE' WHERE c.document_id = d.id) AS chunk_count FROM documents d WHERE d.id = :id"),
            {"id": did})).first()
        if row is None:
            raise AgnError("PLT_NOT_FOUND")
        return document_json(row)

    async def list(self, session: AsyncSession, status: str | None, limit: int, cursor: dict | None) -> dict[str, Any]:
        params: dict[str, Any] = {"n": limit + 1}
        cond = "true"
        if status:
            cond += " AND status = CAST(:st AS knowledge_document)"
            params["st"] = status.upper()
        if cursor:
            cond += " AND (created_at, id) < (CAST(:t AS timestamptz), CAST(:id AS uuid))"
            try:
                params.update(t=datetime.fromisoformat(cursor["t"]), id=uuid.UUID(cursor["id"]))
            except (KeyError, ValueError) as exc:
                raise AgnError("PLT_VALIDATION_FAILED", details=[{"field": "cursor", "reason": "INVALID"}]) from exc
        rows = (await session.execute(text(
            f"SELECT d.*, NULL AS chunk_count FROM documents d WHERE {cond} ORDER BY created_at DESC, id DESC LIMIT :n"),
            params)).all()
        more = len(rows) > limit
        rows = rows[:limit]
        nxt = encode_cursor({"t": rows[-1].created_at.isoformat(), "id": str(rows[-1].id)}) if more else None
        return {"items": [document_json(r) for r in rows], "next_cursor": nxt}

    async def retire(self, session: AsyncSession, actor_id: str, document_id: str, reason: str | None) -> dict[str, Any]:
        doc = await self.get(session, document_id)
        if doc["status"] != "retired":
            await session.execute(text("UPDATE documents SET status = 'RETIRED', retired_at = now() WHERE id = :id"),
                                  {"id": uuid.UUID(document_id)})
            vid = await self.ensure_active_version(session)
            await add_event(session, "knowledge.document.retired.v1", SERVICE, document_id, {
                "document_id": document_id, "index_version": await self.version_number(session, vid)})
            await self._audit(session, actor_id, "knowledge.document.retire", document_id, reason)
        return await self.get(session, document_id)

    # ------------------------------------------------------------------ blue/green re-index (API-05-005)
    async def start_reindex(self, session: AsyncSession, actor_id: str) -> dict[str, Any]:
        if (await session.execute(text("SELECT 1 FROM index_versions WHERE status = 'BUILDING'"))).first():
            raise AgnError("PLT_CONFLICT", "A new index version is already being built.")
        await self.ensure_active_version(session)
        vid = uuid7()
        await session.execute(text(
            "INSERT INTO index_versions (id, embedding_model, embedding_dim, reranker_model) VALUES (:id, :e, 1024, :r)"),
            {"id": vid, "e": self.embedder.model_version, "r": self.reranker.model_version})
        await self._audit(session, actor_id, "knowledge.index.rebuild", str(vid))
        return {"index_version": await self.version_number(session, vid), "status": "building"}

    async def reindex_step(self, session: AsyncSession, batch: int = 64) -> bool:
        """Copies the next batch of active chunks into the building version with fresh embeddings.
        Returns True while work remains; activates the new version (and retires the old) when complete."""
        building = (await session.execute(text(
            "SELECT id FROM index_versions WHERE status = 'BUILDING' ORDER BY created_at LIMIT 1 FOR UPDATE SKIP LOCKED"))
        ).scalar()
        if building is None:
            return False
        active = await self.ensure_active_version(session)
        rows = (await session.execute(text(
            "SELECT a.* FROM chunks a JOIN documents d ON d.id = a.document_id AND d.status = 'INDEXED' "
            "WHERE a.index_version_id = :a AND NOT EXISTS (SELECT 1 FROM chunks b WHERE b.index_version_id = :b "
            "AND b.document_id = a.document_id AND b.seq = a.seq) ORDER BY a.document_id, a.seq LIMIT :n"),
            {"a": active, "b": building, "n": batch})).all()
        if rows:
            vectors = await asyncio.to_thread(self.embedder.embed, [r.text for r in rows])
            for r, v in zip(rows, vectors, strict=True):
                await session.execute(text(
                    "INSERT INTO chunks (id, document_id, index_version_id, seq, section, language, text, embedding, "
                    "token_count) VALUES (:id, :d, :v, :seq, :sec, :l, :t, CAST(:e AS vector), :n)"),
                    {"id": uuid7(), "d": r.document_id, "v": building, "seq": r.seq, "sec": r.section, "l": r.language,
                     "t": r.text, "e": vec(v), "n": r.token_count})
            return True
        # Complete. AGN-DOC-13 §10 gate (Recall@5 ≥ 85 %) runs in ml/evaluation before promotion in production.
        await session.execute(text("UPDATE index_versions SET status = 'RETIRED' WHERE id = :a"), {"a": active})
        await session.execute(text("UPDATE index_versions SET status = 'ACTIVE', activated_at = now() WHERE id = :b"),
                              {"b": building})
        await session.execute(text("DELETE FROM chunks WHERE index_version_id = :a"), {"a": active})
        log.info("index_version_activated", version=str(building))
        return False


def document_json(r) -> dict[str, Any]:
    return {"document_id": str(r.id), "title": r.title, "publisher": r.publisher, "source_url": r.source_url,
            "language": r.language.lower(), "crop_ids": list(r.crop_codes), "disease_codes": list(r.disease_codes),
            "publication_date": iso(r.publication_date), "licence": r.licence, "media_id": str(r.media_id),
            "status": r.status.lower(), "needs_review": r.needs_review, "error": r.error,
            "chunk_count": r.chunk_count, "retired_at": iso(r.retired_at), "created_at": iso(r.created_at)}

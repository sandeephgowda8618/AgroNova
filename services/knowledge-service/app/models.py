"""MDL-02 BGE-M3 dense embeddings and MDL-03 bge-reranker-v2-m3 on ONNX Runtime (CPU, int8; AGN-DOC-13 §6).

HashEmbedder/LexicalReranker are deterministic stand-ins used by tests and when the model store is empty;
they are never selected silently in production (readiness reports which model is loaded)."""
import hashlib
import json
import math
import re
from pathlib import Path
from typing import Protocol

import numpy as np
from agn_common.model_integrity import verify_model

DIM = 1024


class Embedder(Protocol):
    model_version: str

    def embed(self, texts: list[str]) -> np.ndarray: ...
    def count_tokens(self, text: str) -> int: ...


class Reranker(Protocol):
    model_version: str

    def score(self, query: str | list[str], passages: list[str]) -> list[float]: ...


def _manifest_version(path: Path, fallback: str) -> str:
    m = path / "MANIFEST.json"
    if m.exists():
        d = json.loads(m.read_text())
        return f"{d['model_id']}@{d['version']}"
    return fallback


class _Onnx:
    def __init__(self, path: Path, max_len: int, threads: int = 2) -> None:
        import onnxruntime as ort
        from tokenizers import Tokenizer

        verify_model(path)  # AGN-DOC-20 §10: refuse files that do not match the install's SHA-256 values
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = threads  # AGN-DOC-13 §6: 2 intra-op threads
        self.session = ort.InferenceSession(str(path / "model.onnx"), opts, providers=["CPUExecutionProvider"])
        self.inputs = {i.name for i in self.session.get_inputs()}
        self.outputs = [o.name for o in self.session.get_outputs()]
        self.tok = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.tok.enable_truncation(max_len)
        pad = self.tok.token_to_id("<pad>")
        self.tok.enable_padding(pad_id=pad if pad is not None else 1, pad_token="<pad>")
        self.model_version = _manifest_version(path, path.parent.name)

    def _feed(self, encodings) -> dict[str, np.ndarray]:
        feed = {"input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
                "attention_mask": np.array([e.attention_mask for e in encodings], dtype=np.int64)}
        if "token_type_ids" in self.inputs:
            feed["token_type_ids"] = np.zeros_like(feed["input_ids"])
        return {k: v for k, v in feed.items() if k in self.inputs}

    def count_tokens(self, text: str) -> int:
        return len(self.tok.encode(text, add_special_tokens=False).ids)


class OnnxEmbedder(_Onnx):
    """Dense BGE-M3 vector: the [CLS] hidden state, L2-normalised (1024 dimensions)."""

    def __init__(self, path: Path, batch: int = 16) -> None:
        super().__init__(path, max_len=512)
        self.batch = batch

    def embed(self, texts: list[str]) -> np.ndarray:
        out = []
        for i in range(0, len(texts), self.batch):
            enc = self.tok.encode_batch(texts[i:i + self.batch])
            res = dict(zip(self.outputs, self.session.run(None, self._feed(enc)), strict=True))
            vec = res.get("dense_vecs", res.get("sentence_embedding"))
            if vec is None:
                hidden = res.get("last_hidden_state", next(iter(res.values())))
                vec = hidden[:, 0] if hidden.ndim == 3 else hidden
            out.append(vec)
        v = np.concatenate(out).astype(np.float32) if out else np.zeros((0, DIM), np.float32)
        return v / np.maximum(np.linalg.norm(v, axis=1, keepdims=True), 1e-12)


class OnnxReranker(_Onnx):
    """Cross-encoder relevance logit, sigmoid-normalised to 0–1 (AGN-DOC-14 §4)."""

    def __init__(self, path: Path, batch: int = 16, max_len: int = 512, threads: int = 2) -> None:
        super().__init__(path, max_len=max_len, threads=threads)
        self.batch = batch

    def score(self, query: str | list[str], passages: list[str]) -> list[float]:
        """One query for all passages, or one query per passage."""
        queries = [query] * len(passages) if isinstance(query, str) else query
        scores: list[float] = []
        for i in range(0, len(passages), self.batch):
            enc = self.tok.encode_batch(list(zip(queries[i:i + self.batch], passages[i:i + self.batch], strict=True)))
            logits = self.session.run(None, self._feed(enc))[0].reshape(-1)
            scores.extend(float(1 / (1 + math.exp(-x))) for x in logits)
        return scores


# ------------------------------------------------------------------ deterministic stand-ins
WORD = re.compile(r"\w+", re.U)


def _words(text: str) -> list[str]:
    return [w.lower() for w in WORD.findall(text)]


class HashEmbedder:
    """Hashed bag of words and character trigrams; cosine similarity tracks word overlap."""

    model_version = "hash-embedder@0.0.0"

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), DIM), np.float32)
        for row, t in enumerate(texts):
            for w in _words(t):
                for feat in [w] + [w[i:i + 3] for i in range(max(1, len(w) - 2))]:
                    h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=4).digest(), "big")
                    out[row, h % DIM] += 1.0 if feat == w else 0.3
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)

    def count_tokens(self, text: str) -> int:
        return len(_words(text))


class LexicalReranker:
    """Share of query words found in the passage, squashed to 0–1."""

    model_version = "lexical-reranker@0.0.0"

    def score(self, query: str | list[str], passages: list[str]) -> list[float]:
        queries = [query] * len(passages) if isinstance(query, str) else query
        out = []
        for q_text, p in zip(queries, passages, strict=True):
            q = set(_words(q_text))
            out.append(round(len(q & set(_words(p))) / max(len(q), 1), 4))
        return out


def load(store: str, embedding_id: str, reranker_id: str, rerank_max_tokens: int = 512, rerank_threads: int = 2,
         ranker_id: str | None = None) -> tuple[Embedder, Reranker, Reranker | None]:
    """Embedder, MDL-03 reranker and the optional first-stage ranker (RC-014); None when the ranker is not installed,
    in which case MDL-03 scores every candidate."""
    root = Path(store)
    emb_path, rr_path = root / embedding_id / "current", root / reranker_id / "current"
    embedder = OnnxEmbedder(emb_path) if (emb_path / "model.onnx").exists() else HashEmbedder()
    reranker = (OnnxReranker(rr_path, max_len=rerank_max_tokens, threads=rerank_threads)
                if (rr_path / "model.onnx").exists() else LexicalReranker())
    rk_path = root / ranker_id / "current" if ranker_id else None
    ranker = (OnnxReranker(rk_path, max_len=rerank_max_tokens, threads=rerank_threads)
              if rk_path is not None and (rk_path / "model.onnx").exists() else None)
    return embedder, reranker, ranker

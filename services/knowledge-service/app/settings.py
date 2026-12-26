from agn_common.config import ServiceSettings


class KnowledgeSettings(ServiceSettings):
    service_name: str = "knowledge-service"
    grpc_port: int | None = 9105
    model_store: str = "ml/models"
    embedding_model: str = "bge-m3"  # MDL-02
    reranker_model: str = "bge-reranker-v2-m3"  # MDL-03: calibrated scores (gate, Score RPC, rerank_score)
    ranker_model: str = "mmarco-mminilm-l12"  # RC-014 first stage: orders the candidates, ~7× faster than MDL-03
    media_grpc_target: str = "media-service:9115"
    # AGN-DOC-14 §3–4
    chunk_tokens: int = 200  # RC-049: was 350; a passage mixing seed rate, sowing and spacing scored low for each
    chunk_overlap: int = 40
    chunk_min: int = 50
    chunk_max: int = 512
    candidates: int = 50
    rrf_k: int = 60
    fused_keep: int = 30
    # AGN-DOC-14 §4: 30 candidates × 512 tokens. RC-014: the first-stage ranker orders them; MDL-03 re-scores only the
    # best max(verify_min, top_k), so returned scores stay on its calibrated scale. RC-045: with full-length official
    # passages the ranker took ~1.1 s for 30 (over the 1.5 s Search deadline with embedding and SQL); 20 keeps MDL-03's
    # best passage in all 20 test questions (top-4 agreement 0.75 vs 0.79) at ~0.7 s.
    # RC-048: each passage is scored with its document title and section in front ("Crop Production Guide 2020
    # (Horticulture): Tomato — 1. Tomato (Solanum lycopersicum L.)"). Guides name the crop once, in the heading, so a
    # passage like "Irrigate the furrows … life irrigation on the 3rd day" otherwise never says what it is about.
    rerank_context: bool = True
    rerank_context_chars: int = 160
    rerank_top: int = 12  # RC-050: 20 before row passages and any-word keyword search (RC-049)
    row_name_score: float = 0.5  # RC-049: a table row naming the pest or disease asked about scores at least this
    rerank_max_tokens: int = 320  # RC-050: passages are ≤ 200 tokens since RC-049; 512 only padded the batch
    rerank_threads: int = 8  # RC-045: 5 full-length passages on MDL-03 take 1.17 s at 4 threads, 0.65 s at 8 (14-CPU VM)
    verify_min: int = 5
    dedupe_jaccard: float = 0.9
    review_age_years: int = 10  # BR-AST-005 (ast.corpus.review_age)
    # Exact publisher names admitted for synthetic test corpora on development and test stacks (tools/seed_dev.py).
    # Ignored in production, where only BR-AST-005's approved sources are admitted.
    test_publishers: list[str] = []
    ocr_min_chars: int = 50
    hnsw_ef_search: int = 100
    reindex_enabled: bool = True

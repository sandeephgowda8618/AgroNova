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
    chunk_tokens: int = 350
    chunk_overlap: int = 50
    chunk_min: int = 50
    chunk_max: int = 512
    candidates: int = 50
    rrf_k: int = 60
    fused_keep: int = 30
    # AGN-DOC-14 §4: 30 candidates × 512 tokens. RC-014: the first-stage ranker scores all of them (~0.45 s on CPU);
    # MDL-03 re-scores only the best max(verify_min, top_k), so returned scores stay on its calibrated scale.
    rerank_top: int = 30
    rerank_max_tokens: int = 512
    rerank_threads: int = 4
    verify_min: int = 5
    dedupe_jaccard: float = 0.9
    review_age_years: int = 10  # BR-AST-005 (ast.corpus.review_age)
    # Exact publisher names admitted for synthetic test corpora on development and test stacks (tools/seed_dev.py).
    # Ignored in production, where only BR-AST-005's approved sources are admitted.
    test_publishers: list[str] = []
    ocr_min_chars: int = 50
    hnsw_ef_search: int = 100
    reindex_enabled: bool = True

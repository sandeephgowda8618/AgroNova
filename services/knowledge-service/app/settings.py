from agn_common.config import ServiceSettings


class KnowledgeSettings(ServiceSettings):
    service_name: str = "knowledge-service"
    grpc_port: int | None = 9105
    model_store: str = "ml/models"
    embedding_model: str = "bge-m3"  # MDL-02
    reranker_model: str = "bge-reranker-v2-m3"  # MDL-03
    media_grpc_target: str = "media-service:9115"
    # AGN-DOC-14 §3–4
    chunk_tokens: int = 350
    chunk_overlap: int = 50
    chunk_min: int = 50
    chunk_max: int = 512
    candidates: int = 50
    rrf_k: int = 60
    fused_keep: int = 30
    dedupe_jaccard: float = 0.9
    review_age_years: int = 10  # BR-AST-005 (ast.corpus.review_age)
    ocr_min_chars: int = 50
    hnsw_ef_search: int = 100
    reindex_enabled: bool = True

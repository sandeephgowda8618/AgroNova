"""Shared identifier registry for the AgroNova documentation set.
Business-rule IDs are introduced in AGN-DOC-03 and fully specified in AGN-DOC-04.
Never renumber; retire instead."""

BR = {
    # M0 Identity
    "BR-IDN-001": "One account per mobile number and per email address",
    "BR-IDN-002": "Password policy",
    "BR-IDN-003": "Access and refresh token lifetimes and refresh rotation",
    "BR-IDN-004": "Password reset token validity and single use",
    "BR-IDN-005": "Evidence required for Expert and Dealer verification",
    "BR-IDN-006": "Login lockout after repeated failed attempts",
    "BR-IDN-007": "Account deletion and anonymisation",
    # M1 Assistant
    "BR-AST-001": "Retrieval relevance threshold for answering",
    "BR-AST-002": "Citation required for every factual statement",
    "BR-AST-003": "Restricted pesticide and dosage safety policy",
    "BR-AST-004": "Session context window and retention",
    "BR-AST-005": "Corpus document admission criteria",
    "BR-AST-006": "Assistant request rate limit per user",
    # M2 Disease
    "BR-DIS-001": "Image format and size limits",
    "BR-DIS-002": "Image quality thresholds",
    "BR-DIS-003": "Confidence threshold and the unsure decision",
    "BR-DIS-004": "Diagnosis retention and consent for training use",
    "BR-DIS-005": "Model promotion and rollback criteria",
    # M3 Market
    "BR-MKT-001": "Market record validity rules",
    "BR-MKT-002": "Natural key and de-duplication",
    "BR-MKT-003": "Data staleness period",
    "BR-MKT-004": "Price alert crossing semantics and alert limits",
    "BR-MKT-005": "Forecast publication criteria",
    "BR-MKT-006": "Intermittent series classification",
    "BR-MKT-007": "Retraining schedule and drift trigger",
    # M4 Community
    "BR-COM-001": "Post and comment content limits",
    "BR-COM-002": "One vote per user per item",
    "BR-COM-003": "Edit and delete windows",
    "BR-COM-004": "Who may verify an answer",
    "BR-COM-005": "Automatic hold and report thresholds",
    "BR-COM-006": "Moderation sanctions ladder",
    # M5 Dealer
    "BR-DLR-001": "Search radius default and maximum",
    "BR-DLR-002": "Dealer ranking formula",
    "BR-DLR-003": "Review eligibility",
    "BR-DLR-004": "Dealer licence verification",
    # M6 Messaging
    "BR-MSG-001": "Who may message whom",
    "BR-MSG-002": "Group conversation size limit",
    "BR-MSG-003": "Message edit and delete windows",
    "BR-MSG-004": "Message size and attachment limits",
    "BR-MSG-005": "Receipt states only move forward",
    "BR-MSG-006": "Effects of blocking",
    "BR-MSG-007": "Notification de-duplication and preferences",
    "BR-MSG-008": "Expert suggestion ordering",
    # M7 Voice
    "BR-VOX-001": "Audio length and format limits",
    "BR-VOX-002": "Transcription confidence threshold for confirmation",
    "BR-VOX-003": "Language detection fallback",
    # Platform
    "BR-PLT-001": "Platform rate limits",
    "BR-PLT-002": "Audit logging scope",
}


def br(*ids):
    for i in ids:
        assert i in BR, f"unknown business rule {i}"
    return ", ".join(ids)


# ---------------------------------------------------------------- services (AGN-DOC-01 §7, confirmed in AGN-DOC-05)
SERVICES = {
    "SVC-01": ("api-gateway", None, 8000, None),
    "SVC-02": ("identity-service", "agn_identity", 8102, 9102),
    "SVC-03": ("profile-service", "agn_profile", 8103, 9103),
    "SVC-04": ("assistant-service", "agn_assistant", 8104, 9104),
    "SVC-05": ("knowledge-service", "agn_knowledge", 8105, 9105),
    "SVC-06": ("llm-inference-service", None, 8106, 9106),
    "SVC-07": ("speech-language-service", None, 8107, 9107),
    "SVC-08": ("disease-service", "agn_disease", 8108, 9108),
    "SVC-09": ("market-data-service", "agn_market_data", 8109, 9109),
    "SVC-10": ("forecasting-service", "agn_forecasting", 8110, 9110),
    "SVC-11": ("community-service", "agn_community", 8111, 9111),
    "SVC-12": ("dealer-service", "agn_dealer", 8112, 9112),
    "SVC-13": ("messaging-service", "agn_messaging", 8113, 9113),
    "SVC-14": ("notification-service", "agn_notification", 8114, 9114),
    "SVC-15": ("media-service", "agn_media", 8115, 9115),
}

# ---------------------------------------------------------------- events: name -> (producer SVC, partition key, consumers)
EVENTS = {
    "identity.user.registered.v1": ("SVC-02", "user_id", ["SVC-03", "SVC-13"]),
    "identity.role.changed.v1": ("SVC-02", "user_id", ["SVC-03", "SVC-11", "SVC-12", "SVC-13"]),
    "identity.verification.decided.v1": ("SVC-02", "user_id", ["SVC-03", "SVC-12", "SVC-14"]),
    "identity.user.suspended.v1": ("SVC-02", "user_id", ["SVC-11", "SVC-13"]),
    "identity.user.deleted.v1": ("SVC-02", "user_id", ["SVC-03", "SVC-04", "SVC-08", "SVC-11", "SVC-12", "SVC-13", "SVC-14", "SVC-15"]),
    "profile.profile.updated.v1": ("SVC-03", "user_id", ["SVC-04", "SVC-13", "SVC-14"]),
    "platform.audit.recorded.v1": ("all", "actor_id", ["SVC-02"]),
    "knowledge.document.added.v1": ("SVC-05", "document_id", ["SVC-05"]),
    "knowledge.document.indexed.v1": ("SVC-05", "document_id", ["SVC-04"]),
    "knowledge.document.retired.v1": ("SVC-05", "document_id", ["SVC-04"]),
    "disease.diagnosis.requested.v1": ("SVC-08", "diagnosis_id", ["SVC-08"]),
    "disease.diagnosis.completed.v1": ("SVC-08", "user_id", ["SVC-14"]),
    "disease.model.promoted.v1": ("SVC-08", "model_name", ["SVC-08"]),
    "market.price.ingested.v1": ("SVC-09", "series_id", ["SVC-09", "SVC-10"]),
    "market.ingestion.completed.v1": ("SVC-09", "run_id", ["SVC-10"]),
    "market.alert.triggered.v1": ("SVC-09", "user_id", ["SVC-14"]),
    "forecast.forecast.published.v1": ("SVC-10", "series_id", ["SVC-09"]),
    "community.comment.created.v1": ("SVC-11", "post_id", ["SVC-14"]),
    "community.answer.verified.v1": ("SVC-11", "post_id", ["SVC-14"]),
    "community.content.moderated.v1": ("SVC-11", "author_id", ["SVC-14", "SVC-02"]),
    "dealer.inquiry.recorded.v1": ("SVC-12", "dealer_id", ["SVC-10"]),
    "dealer.review.created.v1": ("SVC-12", "dealer_id", ["SVC-14"]),
    "messaging.message.sent.v1": ("SVC-13", "conversation_id", ["SVC-13", "SVC-14"]),
    "messaging.message.transcribed.v1": ("SVC-13", "conversation_id", ["SVC-13"]),
    "notification.notification.created.v1": ("SVC-14", "user_id", ["SVC-13"]),
}

# ---------------------------------------------------------------- architecture decision records
ADR = {
    "ADR-001": "Microservices with a database per service",
    "ADR-002": "Apache Kafka in KRaft mode as the event backbone",
    "ADR-003": "Kong (DB-less, declarative) as the API gateway",
    "ADR-004": "REST at the edge, gRPC for all internal synchronous calls",
    "ADR-005": "Transactional outbox and idempotent consumers",
    "ADR-006": "CloudEvents JSON envelope with JSON Schema contracts in the monorepo",
    "ADR-007": "One PostgreSQL server with a separate database and role per service",
    "ADR-008": "Model serving separated from business services",
    "ADR-009": "Real-time hub inside messaging-service for messages and notifications",
    "ADR-010": "Monorepo with a shared internal library",
    "ADR-011": "Async Python: FastAPI, SQLAlchemy 2 async, aiokafka, grpcio",
    "ADR-012": "Keep fifteen services; run worker and scheduler processes per service",
    "ADR-013": "In-service scheduling with APScheduler and a Redis leader lock",
    "ADR-014": "Audit log stored by identity-service from audit events",
    "ADR-015": "Event-carried state transfer for user roles and blocks",
}


# ---------------------------------------------------------------- platform error codes (AGN-DOC-06); domain codes come from AGN-DOC-04
ERR_PLATFORM = {
    "PLT_VALIDATION_FAILED": ("422", "Request body, query or path failed schema validation"),
    "PLT_UNAUTHENTICATED": ("401", "Missing, malformed or invalid credentials"),
    "PLT_FORBIDDEN": ("403", "Authenticated but the role is not allowed"),
    "PLT_NOT_FOUND": ("404", "Resource does not exist or is not visible to the caller"),
    "PLT_CONFLICT": ("409", "State conflict (stale version, concurrent update)"),
    "PLT_IDEMPOTENCY_MISMATCH": ("422", "Idempotency-Key reused with a different request body"),
    "PLT_PAYLOAD_TOO_LARGE": ("413", "Request exceeds the gateway body limit"),
    "PLT_RATE_LIMITED": ("429", "Rate limit exceeded (BR-PLT-001)"),
    "PLT_SERVICE_UNAVAILABLE": ("503", "Upstream unavailable or circuit open"),
    "PLT_TIMEOUT": ("504", "Upstream exceeded its deadline"),
    "PLT_INTERNAL": ("500", "Unexpected error; details only in logs"),
}


# ---------------------------------------------------------------- entity state machines (AGN-DOC-07); enum values for AGN-DOC-09
STATES = {
    "account": ["ACTIVE", "LOCKED", "SUSPENDED", "DELETED"],
    "verification_application": ["PENDING", "APPROVED", "REJECTED", "EXPIRED"],
    "message_receipt": ["SENT", "DELIVERED", "READ"],
    "message": ["ACTIVE", "EDITED", "DELETED"],
    "diagnosis": ["RECEIVED", "QUEUED", "PROCESSING", "DIAGNOSED", "UNSURE", "HEALTHY", "REJECTED", "FAILED"],
    "disease_model_version": ["REGISTERED", "CANDIDATE", "ACTIVE", "PREVIOUS", "ARCHIVED", "REFUSED"],
    "knowledge_document": ["UPLOADED", "INDEXING", "INDEXED", "FAILED", "RETIRED"],
    "ingestion_run": ["CREATED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED"],
    "price_alert": ["ARMED", "TRIGGERED", "EXPIRED", "DELETED"],
    "forecast": ["PENDING", "BACKTESTING", "PUBLISHED", "BASELINE", "OUTDATED", "FAILED"],
    "community_content": ["PUBLISHED", "HELD", "HIDDEN", "DELETED"],
    "outbox_record": ["PENDING", "PUBLISHED"],
    "consumed_event": ["RECEIVED", "PROCESSED", "RETRYING", "DEAD_LETTERED"],
}


# ---------------------------------------------------------------- model inventory (AGN-DOC-02 §7, decided in AGN-DOC-13)
# id: (purpose, model / HF repo, licence, params_M, format · quantisation, est. RAM GB, owning SVC, runtime, status)
MODELS = {
    "MDL-01": ("Answer generation", "Qwen/Qwen3-1.7B (GGUF Q4_K_M)", "Apache-2.0", 1700, "GGUF · Q4_K_M (1.28 GB file)", 2.0, "SVC-06", "llama.cpp llama-server (Metal on macOS host)", "Decided"),
    "MDL-02": ("Multilingual embeddings", "BAAI/bge-m3", "MIT", 568, "ONNX · int8 dynamic", 0.9, "SVC-05", "ONNX Runtime (CPU)", "Decided (retrieval evaluation in AGN-DOC-14)"),
    "MDL-03": ("Reranking", "BAAI/bge-reranker-v2-m3", "Apache-2.0", 568, "ONNX · int8 dynamic", 0.9, "SVC-05", "ONNX Runtime (CPU)", "Decided (retrieval evaluation in AGN-DOC-14)"),
    "MDL-04": ("Speech-to-text (hi, kn, te, ta)", "ai4bharat/indic-conformer-600m-multilingual", "MIT", 600, "ONNX export · fp32 (int8 evaluated)", 2.6, "SVC-07", "ONNX Runtime (CPU); NeMo as fallback", "Candidate (WER evaluation in AGN-DOC-15)"),
    "MDL-04E": ("Speech-to-text (en) and language identification", "openai/whisper-small", "MIT", 244, "CTranslate2 · int8", 0.6, "SVC-07", "faster-whisper (CPU)", "Candidate (AGN-DOC-15)"),
    "MDL-05": ("Translation", "ai4bharat/indictrans2-en-indic-dist-200M and indic-en-dist-200M", "MIT", 422, "CTranslate2 · int8 (two models)", 0.7, "SVC-07", "CTranslate2 (CPU)", "Decided (chrF evaluation in AGN-DOC-15)"),
    "MDL-06": ("Text-to-speech", "ai4bharat/indic-parler-tts", "Apache-2.0", 938, "safetensors · fp32", 4.0, "SVC-07", "PyTorch + parler-tts (CPU), loaded on demand", "Candidate (listening evaluation in AGN-DOC-15)"),
    "MDL-07": ("Disease classification", "AgroNova leaf-classifier (from timm mobilenetv3_large_100 / efficientnet_b0 weights)", "Apache-2.0 (code and base weights)", 5, "ONNX · fp32", 0.2, "SVC-08", "ONNX Runtime (CPU)", "Candidate (AGN-DOC-16)"),
    "MDL-08": ("Leaf gate", "openai/clip-vit-base-patch32 (zero-shot)", "MIT", 151, "ONNX · fp32", 0.7, "SVC-08", "ONNX Runtime (CPU)", "Candidate (AGN-DOC-16)"),
    "MDL-09": ("Forecasting challenger", "amazon/chronos-bolt-small", "Apache-2.0", 48, "safetensors · fp32", 0.4, "SVC-10", "chronos-forecasting (PyTorch CPU)", "Candidate (AGN-DOC-17)"),
    "MDL-B1": ("Baseline only", "linkanjarad/mobilenet_v2_1.0_224-plant-disease-identification", "other (review required)", 3, "safetensors", 0.1, "ml/evaluation", "Transformers", "Baseline"),
    "MDL-B2": ("Baseline only", "wambugu71/crop_leaf_diseases_vit", "review required", 86, "safetensors", 0.4, "ml/evaluation", "Transformers", "Baseline"),
}
REJECTED_MODELS = {
    "facebook/mms-tts": "Licence CC-BY-NC-4.0 (non-commercial) conflicts with ADR-018",
    "openai/whisper-small for hi/kn/te/ta": "Published fine-tuning reports show baseline WER above 100% on Telugu; kept for English and language identification only",
    "Qwen/Qwen3-4B": "Kept as benchmark comparison; ~2.5 GB Q4_K_M file and slower generation do not fit the 24 GB budget alongside the stack",
}
ADR.update({
    "ADR-016": "LLM served by llama.cpp running natively on the macOS host (Metal), behind the containerised llm-inference-service",
    "ADR-017": "CPU models exported to ONNX Runtime or CTranslate2 with int8 quantisation",
    "ADR-018": "Only models and datasets whose licences permit commercial use are adopted",
})

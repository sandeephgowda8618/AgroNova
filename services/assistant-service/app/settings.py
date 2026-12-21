from agn_common.config import ServiceSettings


class AssistantSettings(ServiceSettings):
    request_deadline_s: float = 15.0  # AI-backed requests (AGN-DOC-19 §4)
    service_name: str = "assistant-service"
    grpc_port: int | None = None
    knowledge_grpc_target: str = "knowledge-service:9105"
    llm_grpc_target: str = "llm-inference-service:9106"
    speech_grpc_target: str = "speech-language-service:9107"
    market_grpc_target: str = "market-data-service:9109"
    disease_grpc_target: str = "disease-service:9108"
    profile_grpc_target: str = "profile-service:9103"
    relevance_min: float = 0.35  # BR-AST-001 (initial, OQ-BR-01)
    support_min: float = 0.50  # BR-AST-002
    max_citations: int = 5  # BR-AST-002
    regen_max: int = 1  # BR-AST-002
    stt_min: float = 0.70  # BR-VOX-002
    context_turns: int = 10  # BR-AST-004
    context_tokens: int = 3000
    passage_tokens: int = 2000
    rate_per_hour: int = 30  # BR-AST-006
    rate_per_day: int = 200
    session_retention_days: int = 180
    crop_boost: float = 0.05
    max_tokens: int = 400
    temperature: float = 0.2

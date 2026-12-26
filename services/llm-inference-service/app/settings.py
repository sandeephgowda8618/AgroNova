from agn_common.config import ServiceSettings


class LlmSettings(ServiceSettings):
    service_name: str = "llm-inference-service"
    grpc_port: int | None = 9106
    # ADR-016: llama-server runs natively on the macOS host (Metal); containers reach it via host.docker.internal.
    llama_url: str = "http://localhost:8081"
    model_store: str = "ml/models"
    model_id: str = "qwen3.5-4b-q4km"  # RC-049
    slots: int = 2  # AGN-DOC-13 §6: 2 parallel slots × 4,096-token context
    queue_depth: int = 8  # extra requests get RESOURCE_EXHAUSTED
    context_length: int = 4096
    first_token_timeout_s: float = 5.0  # AGN-DOC-05 §6.1 (5 s first token, 30 s total)
    total_timeout_s: float = 30.0
    warmup_interval_s: float = 15.0

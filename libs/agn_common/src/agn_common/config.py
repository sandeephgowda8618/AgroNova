"""Base settings every service extends. Values come from environment variables (AP-10: no secrets in code)."""
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ServiceSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AGN_", env_file=".env", extra="ignore")

    service_name: str = "agn-service"
    service_version: str = "0.1.0"
    environment: str = "local"
    log_level: str = "INFO"
    log_json: bool = True

    database_url: str | None = None  # postgresql+asyncpg://...
    redis_url: str = "redis://localhost:6379/0"
    redis_rl_url: str = "redis://localhost:6379/1"  # counters, locks, idempotency (logical DB 1, AGN-DOC-11)
    kafka_bootstrap: str = "localhost:9092"
    kafka_enabled: bool = True
    outbox_relay_enabled: bool = True

    # Access-token verification (AGN-DOC-20 §4.2)
    jwt_issuer: str = "https://identity.agronova.local"
    jwt_audience: str = "agronova-api"
    jwks_url: str | None = "http://identity-service:8102/api/v1/auth/jwks.json"
    jwks_path: str | None = None  # file alternative for tests and offline runs
    jwt_leeway_s: int = 30

    grpc_port: int | None = None
    secrets_dir: str = "/run/secrets/agn"  # service keys (tools/gen_secrets.py)

    # AGN-DOC-19 §4: each HTTP request's budget for downstream calls (2 s ordinary, 15 s for AI-backed services).
    request_deadline_s: float = 2.0
    otel_endpoint: str | None = None  # OTLP/HTTP collector, e.g. http://otel-collector:4318 (AGN-DOC-19 §8)
    trace_sample_ratio: float = 1.0  # development: every trace; the collector tail-samples load tests

    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

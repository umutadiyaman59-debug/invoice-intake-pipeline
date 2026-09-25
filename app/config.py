"""Runtime configuration, loaded from environment variables (12-factor)."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    # Storage & messaging
    database_url: str = "sqlite:///./local.db"
    broker_url: str = "memory://"
    redis_url: str | None = None  # rate limiting + dead-letter queue; None falls back to in-process

    # Auth: comma-separated "tenant:key" pairs, e.g. "acme:k1,globex:k2"
    api_keys: str = "demo:dev-key"

    # LLM
    llm_provider: Literal["anthropic", "mock"] = "mock"
    llm_model: str = "claude-opus-5"
    llm_max_tokens: int = 4096
    llm_timeout_s: float = 60.0
    llm_refusal_fallback: bool = True  # server-side fallback on policy refusals (Claude API only)
    mock_latency_ms: int = 0
    # USD per million tokens, used for the per-document cost metric
    llm_input_price_per_mtok: float = 5.0
    llm_output_price_per_mtok: float = 25.0

    # Limits & reliability
    max_payload_chars: int = 50_000
    rate_limit_per_minute: int = 600
    task_max_retries: int = 4
    task_retry_base_s: float = 2.0

    # Worker metrics exporter port (Prometheus)
    worker_metrics_port: int = 9100

    @property
    def tenants_by_key(self) -> dict[str, str]:
        pairs: dict[str, str] = {}
        for item in self.api_keys.split(","):
            item = item.strip()
            if not item:
                continue
            tenant, _, key = item.partition(":")
            if key:
                pairs[key.strip()] = tenant.strip()
        return pairs


@lru_cache
def get_settings() -> Settings:
    return Settings()

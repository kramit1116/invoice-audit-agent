"""Configuration from environment variables. Nothing here has a secret default."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="APP_", extra="ignore")

    database_url: str = "postgresql+psycopg://audit_app:audit_app@localhost:5432/invoice_audit"
    storage_dir: Path = Path("storage")
    results_dir: Path = Path("results")

    # Who may call the API from a browser. Requests that change something must come from here.
    allowed_origins: list[str] = ["http://localhost:3000"]
    cookie_secure: bool = False
    session_hours: int = 12
    login_attempts_per_minute: int = 10

    max_upload_mb: int = 10
    max_pages: int = 5

    # rules: no model. local: model for every invoice. cascade: model only when rules are in doubt.
    reader: Literal["rules", "local", "cascade", "claude"] = "rules"
    local_model_url: str = "http://localhost:8091"
    local_model: str = "Qwen3.5-2B-Q4_K_M"
    model_timeout_seconds: float = 180.0

    worker_lease_seconds: float = 30.0
    worker_poll_seconds: float = 2.0
    worker_metrics_port: int = 9101
    job_max_attempts: int = Field(default=3, ge=1)

    otlp_endpoint: str | None = None
    log_level: str = "INFO"
    log_json: bool = True

    mcp_database_url: SecretStr | None = None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()

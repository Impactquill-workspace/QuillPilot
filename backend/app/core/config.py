"""Application settings loaded from environment variables."""

from functools import lru_cache
import os
from pathlib import Path
from typing import Annotated, List

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ROOT_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Typed runtime configuration for API and worker processes."""

    model_config = SettingsConfigDict(
        env_file=(str(ROOT_ENV_FILE), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "QuillPilot API"
    app_env: str = "development"
    debug: bool = True
    api_v1_prefix: str = "/api/v1"
    secret_key: str = "dev-secret-key-change-before-production"
    token_encryption_key: str = ""

    cors_origins: Annotated[List[str], NoDecode] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]

    database_url: str = "sqlite:///./quillpilot.db"
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    celery_task_always_eager: bool = False

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = "http://localhost:8000/api/v1/auth/google/callback"

    public_base_url: str = "http://localhost:8000"
    google_cloud_project_id: str = ""
    gmail_pubsub_topic: str = ""
    gmail_pubsub_verification_token: str = ""

    sentry_dsn: str = ""
    otel_service_name: str = "quillpilot-api"
    data_retention_days: int = 90

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: str | List[str]) -> List[str]:
        """Accept comma-separated CORS origins from env vars."""
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value


_cached_env_mtime: float | None = None


def _current_env_mtime() -> float | None:
    try:
        return ROOT_ENV_FILE.stat().st_mtime
    except OSError:
        return None


@lru_cache
def _build_settings() -> Settings:
    return Settings()


def get_settings() -> Settings:
    """Return application settings, auto-reloading when root .env changes on disk."""
    global _cached_env_mtime
    current_mtime = _current_env_mtime()
    if _cached_env_mtime != current_mtime:
        _build_settings.cache_clear()
        _cached_env_mtime = current_mtime
    return _build_settings()


get_settings.cache_clear = _build_settings.cache_clear  # type: ignore[attr-defined]


def update_public_base_url_env(new_url: str) -> Settings:
    """Persist PUBLIC_BASE_URL into root .env and refresh cached settings immediately."""
    cleaned = new_url.strip().rstrip("/")
    os.environ["PUBLIC_BASE_URL"] = cleaned

    if ROOT_ENV_FILE.exists():
        lines = ROOT_ENV_FILE.read_text(encoding="utf-8").splitlines()
    else:
        lines = []

    updated_lines: list[str] = []
    replaced = False
    for line in lines:
        if line.strip().startswith("PUBLIC_BASE_URL="):
            updated_lines.append(f"PUBLIC_BASE_URL={cleaned}")
            replaced = True
        else:
            updated_lines.append(line)
    if not replaced:
        updated_lines.append(f"PUBLIC_BASE_URL={cleaned}")

    ROOT_ENV_FILE.write_text("\n".join(updated_lines) + "\n", encoding="utf-8")
    _build_settings.cache_clear()
    global _cached_env_mtime
    _cached_env_mtime = _current_env_mtime()
    return _build_settings()

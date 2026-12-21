"""Environment-driven settings for the ATLAS backend."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Validated runtime settings loaded from environment variables or root .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ATLAS"
    app_version: str = "1.0.0"
    app_phase: str = "phase-15"
    scheduler_enabled: bool = True
    app_env: Literal["development", "test", "local"] = "development"

    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_v1_prefix: str = "/api/v1"
    frontend_origin: str = "http://127.0.0.1:5173"

    # Local Ollama inference settings (Phase 03 & Phase 06 embeddings)
    ollama_base_url: str | None = "http://127.0.0.1:11434"
    ollama_model: str = "qwen3:4b-instruct"
    ollama_embed_model: str = "nomic-embed-text"
    ollama_timeout_seconds: float = Field(default=120.0, ge=5.0, le=300.0)
    ollama_connect_timeout_seconds: float = Field(default=5.0, ge=1.0, le=30.0)
    model_max_input_chars: int = Field(default=8000, ge=100, le=32000)
    model_max_output_tokens: int = Field(default=512, ge=32, le=2048)
    model_max_concurrent_requests: int = Field(default=1, ge=1, le=2)

    # Local PostgreSQL & document storage settings (Phase 04 & Phase 06)
    database_url: str | None = None
    data_dir: Path = Path("D:/Projects/Atlas/data")
    document_max_file_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    document_import_roots: str = ""

    # Agent harness safety & policy settings (Phase 07 & Phase 12)
    harness_external_writes_enabled: bool = False
    harness_local_writes_auto_allowed: bool = False
    harness_destructive_writes_enabled: bool = False
    harness_max_calls_per_run: int = Field(default=8, ge=1, le=50)
    harness_max_run_runtime_seconds: float = Field(default=30.0, ge=1.0, le=300.0)

    # LangGraph workflow & specialized agent limits (Phases 08-09)
    workflow_max_steps: int = Field(default=12, ge=3, le=40)
    workflow_recursion_limit: int = Field(default=25, ge=5, le=100)
    workflow_timeout_seconds: float = Field(default=240.0, ge=5.0, le=600.0)
    workflow_max_delegated_agents: int = Field(default=3, ge=1, le=6)
    workflow_max_delegation_depth: int = Field(default=1, ge=1, le=3)
    workflow_max_context_chars: int = Field(default=12000, ge=2000, le=32000)

    # Read-only GitHub integration settings (Phase 10)
    github_api_base_url: str = "https://api.github.com"
    github_api_version: str = "2022-11-28"
    github_timeout_seconds: float = Field(default=15.0, ge=2.0, le=60.0)
    github_sync_initial_days: int = Field(default=30, ge=1, le=365)
    github_sync_max_items_per_repo: int = Field(default=50, ge=5, le=200)

    # Read-only Google OAuth / Gmail / Calendar settings (Phase 11)
    google_oauth_auth_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_oauth_token_url: str = "https://oauth2.googleapis.com/token"
    google_oauth_revoke_url: str = "https://oauth2.googleapis.com/revoke"
    google_api_base_url: str = "https://www.googleapis.com"
    google_timeout_seconds: float = Field(default=15.0, ge=2.0, le=60.0)
    gmail_sync_initial_days: int = Field(default=14, ge=1, le=90)
    gmail_sync_max_messages: int = Field(default=30, ge=5, le=100)
    calendar_sync_past_days: int = Field(default=7, ge=0, le=30)
    calendar_sync_future_days: int = Field(default=30, ge=1, le=180)


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()

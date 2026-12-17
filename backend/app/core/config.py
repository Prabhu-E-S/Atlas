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
    app_version: str = "0.1.0"
    app_phase: str = "phase-02"
    app_env: Literal["development", "test", "local"] = "development"

    api_host: str = "127.0.0.1"
    api_port: int = Field(default=8000, ge=1, le=65535)
    api_v1_prefix: str = "/api/v1"
    frontend_origin: str = "http://127.0.0.1:5173"

    # Optional service configurations deferred to later phases (Phases 03-04)
    database_url: str | None = None
    ollama_base_url: str | None = None
    ollama_model: str | None = None
    data_dir: Path = Path("D:/Projects/Atlas/data")


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()

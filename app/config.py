"""Application settings loaded from environment variables.

All sensitive values are secrets — never log them.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # LLM
    llm_provider: Literal["openai", "anthropic"] = Field(default="openai")
    model_name: str = Field(default="gpt-4o-mini")
    openai_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    llm_timeout_seconds: float = Field(default=25.0, ge=1.0, le=60.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)

    # Server
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8080, ge=1, le=65535)
    log_level: str = Field(default="INFO")

    @property
    def has_openai(self) -> bool:
        return self.openai_api_key is not None

    @property
    def has_anthropic(self) -> bool:
        return self.anthropic_api_key is not None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
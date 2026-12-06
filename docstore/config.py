"""Configuration from environment variables or `.env` (XC-03)."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url_rw: str
    database_url_ro: str
    database_url_owner: str | None = None
    dbos_system_database_url: str

    embed_provider: Literal["azure", "fake"] = "azure"
    azure_auth: Literal["managed_identity", "api_key"] = "managed_identity"
    azure_openai_endpoint: str | None = None
    azure_openai_api_key: str | None = None
    azure_openai_api_version: str = "2024-10-21"
    embed_deployment: str = "text-embedding-3-large"
    embed_dimensions: int = 1024
    embed_batch: int = 64
    embed_tpm_limit: int | None = None
    embed_usd_per_million_tokens: float = 0.13
    tiktoken_encoding: str = "cl100k_base"

    chunk_tokens: int = 500
    chunk_overlap: int = 50
    pdf_min_chars_per_page: int = 50
    max_attempts: int = 3

    queue_concurrency_scan: int = 1
    queue_concurrency_extract: int = max((os.cpu_count() or 4) - 2, 1)
    queue_concurrency_embed: int = 1
    executor_id: str | None = None

    search_pool: int = 100
    rrf_k: int = 60
    client_similarity: float = 0.4

    panel_user: str = "admin"
    panel_password_hash: str | None = None
    mcp_tokens: str = ""  # comma-separated

    rules_dir: Path = Path("rules")
    schema_dir: Path = Path("schema")

    @property
    def mcp_token_list(self) -> list[str]:
        return [t.strip() for t in self.mcp_tokens.split(",") if t.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from the environment

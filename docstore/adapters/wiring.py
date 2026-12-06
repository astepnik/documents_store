"""Composition root: builds adapters from settings. Inbound adapters get their dependencies here."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

import yaml

from docstore.adapters.outbound.embeddings import AzureFoundryEmbedder, FakeEmbedder
from docstore.adapters.outbound.extractors import DocxExtractor, EmailExtractor, PdfTextExtractor
from docstore.adapters.outbound.local_source import LocalSource
from docstore.adapters.outbound.pg_read import PgReadStore
from docstore.adapters.outbound.pg_write import PgWriteStore
from docstore.adapters.outbound.tokenizer import TiktokenTokenizer
from docstore.application.commands import IngestSettings
from docstore.application.queries import SearchConfig
from docstore.config import Settings
from docstore.domain.rules import RuleSet, parse_rules
from docstore.ports.protocols import Embedder, SourceStore, TextExtractor, WorkQueue


def load_rules(rules_dir: Path) -> RuleSet:
    def read(name: str) -> Any:
        path = rules_dir / name
        return yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None

    return parse_rules(read("path_rules.yaml") or [], read("regex_rules.yaml") or {})


@dataclass
class Container:
    settings: Settings
    _queue: WorkQueue | None = field(default=None, repr=False)

    @cached_property
    def write_store(self) -> PgWriteStore:
        return PgWriteStore(self.settings.database_url_rw, self.settings.database_url_owner)

    @cached_property
    def read_store(self) -> PgReadStore:
        return PgReadStore(self.settings.database_url_ro, self.settings.client_similarity)

    @cached_property
    def tokenizer(self) -> TiktokenTokenizer:
        return TiktokenTokenizer(self.settings.tiktoken_encoding)

    @cached_property
    def embedder(self) -> Embedder:
        s = self.settings
        if s.embed_provider == "fake":
            return FakeEmbedder(s.embed_dimensions)
        if not s.azure_openai_endpoint:
            raise ValueError("AZURE_OPENAI_ENDPOINT is not set")
        return AzureFoundryEmbedder(
            endpoint=s.azure_openai_endpoint,
            deployment=s.embed_deployment,
            dimensions=s.embed_dimensions,
            api_version=s.azure_openai_api_version,
            auth=s.azure_auth,
            api_key=s.azure_openai_api_key,
            tpm_limit=s.embed_tpm_limit,
            count_tokens=self.tokenizer.count,
        )

    @cached_property
    def sources(self) -> dict[str, SourceStore]:
        return {"local": LocalSource()}

    @cached_property
    def extractors(self) -> dict[str, TextExtractor]:
        email = EmailExtractor()
        return {
            "pdf": PdfTextExtractor(self.settings.pdf_min_chars_per_page),
            "docx": DocxExtractor(),
            "eml": email,
            "msg": email,
        }

    @cached_property
    def rules(self) -> RuleSet:
        return load_rules(self.settings.rules_dir)

    @property
    def queue(self) -> WorkQueue:
        if self._queue is None:
            from docstore.adapters.outbound.queue import DbosWorkQueue  # noqa: PLC0415

            self._queue = DbosWorkQueue(self.settings.dbos_system_database_url)
        return self._queue

    @cached_property
    def ingest(self) -> IngestSettings:
        s = self.settings
        return IngestSettings(
            chunk_tokens=s.chunk_tokens, chunk_overlap=s.chunk_overlap, embed_batch=s.embed_batch
        )

    @cached_property
    def search_config(self) -> SearchConfig:
        return SearchConfig(pool=self.settings.search_pool, rrf_k=self.settings.rrf_k)

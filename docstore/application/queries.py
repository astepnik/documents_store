"""Query handlers (QRY-*). Read-only role; the panel, MCP and CLI call these same functions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from docstore.ports.errors import PermanentError, TransientError
from docstore.ports.protocols import Embedder, ReadStore

Mode = Literal["hybrid", "fulltext", "fuzzy", "vector"]
MAX_LIMIT = 100
MAX_READ_CHUNKS = 50


class SearchArgs(BaseModel):
    """QRY-01 input, validated the same way for every caller."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = Field(default=None, max_length=1000)
    mode: Mode = "hybrid"
    doc_type: str | None = None
    client: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    path_prefix: str | None = None
    limit: int = Field(default=20, ge=1, le=MAX_LIMIT)

    @model_validator(mode="after")
    def _text_required(self) -> SearchArgs:
        if self.text is not None and not self.text.strip():
            self.text = None
        if self.text is None and self.mode != "hybrid":
            raise ValueError(f"mode {self.mode} needs text")
        filters = (self.doc_type, self.client, self.date_from, self.date_to, self.path_prefix)
        if self.text is None and all(f is None for f in filters):
            raise ValueError("search needs text or at least one filter")
        return self


@dataclass(frozen=True)
class SearchConfig:
    pool: int = 100
    rrf_k: int = 60


def search(
    store: ReadStore, embedder: Embedder | None, args: SearchArgs, cfg: SearchConfig
) -> dict[str, Any]:
    notes: list[str] = []
    ft: list[tuple[int, int, float]] = []
    vec: list[tuple[int, int, float]] = []
    if args.text is None:
        ranked = store.search_filters_only(args, args.limit)
        return {"hits": _attach(store, ranked, None, {}, {}), "notes": notes}

    if args.mode == "fuzzy":
        ranked = store.search_fuzzy(args.text, args, args.limit)
        return {"hits": _attach(store, ranked, args.text, {}, {}), "notes": notes}

    if args.mode in ("fulltext", "hybrid"):
        ft = store.search_fulltext(args.text, args, cfg.pool)
    if args.mode in ("vector", "hybrid"):
        try:
            if embedder is None:
                raise TransientError("no embedder configured")
            qvec = embedder.embed([args.text])[0]
            vec = store.search_vector(qvec, args, cfg.pool)
        except (TransientError, PermanentError) as exc:
            if args.mode == "vector":
                raise
            notes.append(f"vector_unavailable: {exc}")  # QRY-01.9

    ft_rank = _best_rank(ft)
    vec_rank = _best_rank(vec)
    best_chunk: dict[int, int] = {}
    for doc_id, ord_, _ in [*ft, *vec]:
        best_chunk.setdefault(doc_id, ord_)
    scores: dict[int, float] = {}
    for ranks in (ft_rank, vec_rank):
        for doc_id, rank in ranks.items():
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (cfg.rrf_k + rank)
    order = sorted(scores, key=lambda d: -scores[d])[: args.limit]
    ranked = [(d, best_chunk[d], scores[d]) for d in order]
    return {"hits": _attach(store, ranked, args.text, ft_rank, vec_rank), "notes": notes}


def _best_rank(rows: list[tuple[int, int, float]]) -> dict[int, int]:
    """Document rank = rank of its best chunk in the list (1-based)."""
    out: dict[int, int] = {}
    for doc_id, _, _ in rows:
        if doc_id not in out:
            out[doc_id] = len(out) + 1
    return out


def _attach(
    store: ReadStore,
    ranked: list[tuple[int, int, float]],
    text: str | None,
    ft_rank: dict[int, int],
    vec_rank: dict[int, int],
) -> list[dict[str, Any]]:
    info = store.hits([(d, o) for d, o, _ in ranked], text)
    out = []
    for doc_id, ord_, score in ranked:
        row = dict(info.get(doc_id, {}))
        row.update(
            doc_id=doc_id,
            chunk_ord=ord_,
            score=round(score, 6),
            fulltext_rank=ft_rank.get(doc_id),
            vector_rank=vec_rank.get(doc_id),
        )
        out.append(row)
    return out


def read(
    store: ReadStore, doc_id: int, chunk_from: int = 0, chunk_to: int | None = None
) -> dict[str, Any]:
    """QRY-02."""
    if chunk_from < 0:
        raise ValueError("chunk_from must be >= 0")
    last = chunk_from + MAX_READ_CHUNKS - 1
    chunk_to = last if chunk_to is None else min(chunk_to, last)
    if chunk_to < chunk_from:
        raise ValueError("chunk_to must be >= chunk_from")
    doc = store.read(doc_id, chunk_from, chunk_to)
    if doc is None:
        raise LookupError(f"document {doc_id} not found")
    return doc


def list_path(
    store: ReadStore, source_id: int, prefix: str = "", cursor: str | None = None
) -> dict[str, Any]:
    """QRY-03."""
    prefix = prefix.strip("/")
    return store.list_path(source_id, f"{prefix}/" if prefix else "", cursor, 500)


def ingestion_status(store: ReadStore) -> dict[str, Any]:
    """QRY-04."""
    return store.ingestion_status()


def failed_files(store: ReadStore, page: int = 0) -> list[dict[str, Any]]:
    return store.failed_files(page * 50, 50)


def get_document(store: ReadStore, doc_id: int) -> dict[str, Any]:
    """QRY-05."""
    doc = store.get_document(doc_id)
    if doc is None:
        raise LookupError(f"document {doc_id} not found")
    return doc


def list_sources(store: ReadStore) -> list[dict[str, Any]]:
    """QRY-06."""
    return store.list_sources()


def scan_report(
    store: ReadStore, scan_id: int, usd_per_million_tokens: float, tpm_limit: int | None
) -> dict[str, Any]:
    """ING-10.3: throughput of a sample scan and the 50 GB extrapolation."""
    r = store.scan_report(scan_id)
    gb = 50
    mb_done = r["mb_extracted"] or 0.0
    tokens = r["tokens_embedded"] or 0
    factor = (gb * 1024 / mb_done) if mb_done else None
    r["cost_usd"] = round(tokens / 1e6 * usd_per_million_tokens, 2)
    r["extrapolation_50gb"] = (
        None
        if factor is None
        else {
            "tokens": int(tokens * factor),
            "embed_cost_usd": round(tokens * factor / 1e6 * usd_per_million_tokens, 2),
            "extract_hours": round(r["extract_hours"] * factor, 1) if r["extract_hours"] else None,
            "embed_hours_at_quota": round(tokens * factor / tpm_limit / 60, 1)
            if tpm_limit
            else None,
            "db_gb": round(r["db_bytes"] * factor / 1024**3, 1),
        }
    )
    return r

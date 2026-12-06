"""Command handlers (CMD-*). Each runs on the write role and is safe to repeat."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from docstore.domain import metadata
from docstore.domain.chunking import chunk_blocks
from docstore.domain.kinds import kind_of
from docstore.domain.model import FileRecord, FileStat
from docstore.domain.rules import RuleSet, apply_path_rules, apply_regex_rules
from docstore.domain.status import IN_PROGRESS, Status, check_transition
from docstore.ports.errors import PermanentError
from docstore.ports.protocols import (
    Embedder,
    SourceStore,
    TextExtractor,
    Tokenizer,
    WorkQueue,
    WriteStore,
)

SKIP_REASONS = frozenset({"no_text", "no_text_layer", "unsupported_type"})
STAGES = ("scan", "extract", "embed")
ENQUEUE_PAGE = 1000


@dataclass(frozen=True)
class IngestSettings:
    chunk_tokens: int = 500
    chunk_overlap: int = 50
    embed_batch: int = 64


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def file_version(f: FileRecord) -> str:
    """Part of the file workflow ID (WF-01.1): changes whenever the content may have changed."""
    if f.etag:
        return f.etag
    mtime = int(f.fs_mtime.timestamp()) if f.fs_mtime else 0
    return f"{f.size_bytes}-{mtime}"


def file_workflow_id(f: FileRecord) -> str:
    return f"file:{f.id}:{file_version(f)}:{f.retry}"


# CMD-01
def register_source(
    store: WriteStore,
    sources: Mapping[str, SourceStore],
    name: str,
    kind: str,
    uri: str,
    settings: dict[str, Any] | None = None,
) -> int:
    if kind not in sources:
        raise PermanentError("unsupported_source", f"kind {kind} is not available yet")
    with store.transaction() as tx:
        source_id = tx.insert_source(name, kind, uri, settings or {})
        source = tx.get_source(source_id)
        # Test listing: fails the transaction if the source cannot be read.
        next(iter(sources[kind].walk(source)), None)
    return source_id


# CMD-02
def start_scan(
    store: WriteStore, queue: WorkQueue, source_id: int, sample_bytes: int | None = None
) -> int:
    with store.transaction() as tx:
        tx.get_source(source_id)
        scan_id = tx.insert_scan(source_id, sample_bytes)
    queue.enqueue("scan", [scan_id], f"scan:{scan_id}", "scan")
    return scan_id


# CMD-03
def set_stage_paused(store: WriteStore, stage: str, paused: bool) -> None:
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage}")
    with store.transaction() as tx:
        tx.set_stage_paused(stage, paused)


def stage_paused(store: WriteStore, stage: str) -> bool:
    with store.transaction() as tx:
        return tx.stage_paused(stage)


# CMD-04
def retry_files(store: WriteStore, queue: WorkQueue, file_id: int | None = None) -> int:
    with store.transaction() as tx:
        ids = tx.failed_file_ids(file_id)
        records = [tx.reset_for_retry(i) for i in ids]
    for f in records:
        queue.enqueue("file", [f.id], file_workflow_id(f), "extract")
    return len(records)


# CMD-07
def build_vector_index(store: WriteStore, force: bool = False) -> Literal["exists", "built"]:
    with store.transaction() as tx:
        if tx.vector_index_exists():
            return "exists"
        backlog = tx.embed_backlog()
    if backlog and not force:
        raise PermanentError("embed_backlog", f"{backlog} files still wait for embeddings")
    store.build_vector_index()
    return "built"


# CMD-08
def record_scan_batch(
    store: WriteStore, scan_id: int, source_id: int, stats: Sequence[FileStat]
) -> dict[str, int]:
    counts = {"n_new": 0, "n_changed": 0, "n_unchanged": 0}
    with store.transaction() as tx:
        known = tx.files_by_paths(source_id, [s.path for s in stats])
        for stat in stats:
            kind = kind_of(stat.path)
            status, error = (
                (Status.NEW, None) if kind != "other" else (Status.SKIPPED, "unsupported_type")
            )
            old = known.get(stat.path)
            if old is None:
                tx.upsert_file(source_id, scan_id, stat, kind, status, error)
                counts["n_new"] += 1
            elif _unchanged(old, stat):
                tx.touch_file(old.id, scan_id)
                counts["n_unchanged"] += 1
            elif old.status in IN_PROGRESS:
                tx.touch_file(old.id, scan_id)  # picked up by the next scan
                counts["n_unchanged"] += 1
            else:
                tx.upsert_file(source_id, scan_id, stat, kind, status, error)
                counts["n_changed"] += 1
        tx.add_scan_counts(scan_id, counts)
    return counts


def _unchanged(old: FileRecord, stat: FileStat) -> bool:
    if stat.etag is not None:
        return old.etag == stat.etag
    return (
        old.size_bytes == stat.size_bytes
        and old.fs_mtime is not None
        and int(old.fs_mtime.timestamp()) == int(stat.mtime.timestamp())
    )


def enqueue_new_files(
    store: WriteStore, queue: WorkQueue, scan_id: int, after_key: str, budget_bytes: int | None
) -> tuple[str | None, int]:
    """Queue the next page of `new` files in md5(path) order (ING-10.1).

    Returns the key to continue after (None when finished) and the bytes queued.
    """
    with store.transaction() as tx:
        scan = tx.get_scan(scan_id)
        page = tx.next_new_files(scan["source_id"], after_key, ENQUEUE_PAGE)
    queued = 0
    for _key, f in page:
        if budget_bytes is not None and queued >= budget_bytes:
            return None, queued
        queue.enqueue("file", [f.id], file_workflow_id(f), "extract")
        queued += f.size_bytes or 0
    if len(page) < ENQUEUE_PAGE:
        return None, queued
    return page[-1][0], queued


def finish_scan(store: WriteStore, scan_id: int) -> None:
    with store.transaction() as tx:
        tx.finish_scan(scan_id)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# CMD-09
def extract_file(
    store: WriteStore,
    sources: Mapping[str, SourceStore],
    extractors: Mapping[str, TextExtractor],
    tokenizer: Tokenizer,
    rules: RuleSet,
    settings: IngestSettings,
    file_id: int,
) -> str:
    with store.transaction() as tx:
        f = tx.get_file(file_id, lock=True)
        if f.status not in (Status.NEW, Status.EXTRACTING):
            return f.status  # already handled by an earlier run of this workflow
        tx.set_status(f.id, check_transition(f.status, Status.EXTRACTING), claimed_at=True)
        source = tx.get_source(f.source_id)

    with sources[source.kind].fetch(source, f) as local:
        sha = _sha256(local)
        with store.transaction() as tx:
            if sha == f.sha256 and tx.document_complete(f.id):
                tx.set_status(f.id, Status.DONE, done_at=True)
                return "unchanged"
            dup = tx.find_duplicate(sha, f.id)
            if dup is not None:
                tx.set_status(f.id, Status.SKIPPED, sha256=sha, duplicate_of=dup, error="duplicate")
                if f.last_scan_id:
                    tx.add_scan_counts(f.last_scan_id, {"n_duplicate": 1})
                return Status.SKIPPED
            tx.set_status(f.id, Status.EXTRACTING, sha256=sha, duplicate_of=None)

        kind = f.kind or kind_of(f.path)
        try:
            extracted = extractors[kind].extract(local, kind)
        except PermanentError as exc:
            if exc.reason in SKIP_REASONS:
                with store.transaction() as tx:
                    tx.set_status(f.id, Status.SKIPPED, error=str(exc)[:300])
                return Status.SKIPPED
            raise

    chunks = chunk_blocks(
        extracted.blocks,
        tokenizer.offsets,
        settings.chunk_tokens,
        settings.chunk_overlap,
        header=extracted.header_line,
    )
    if not chunks:
        with store.transaction() as tx:
            tx.set_status(f.id, Status.SKIPPED, error="no_text")
        return Status.SKIPPED

    at = _now()
    file_entries = {
        k: metadata.entry(v, 0.95, at, f"file:{k}") for k, v in extracted.file_fields.items() if v
    }
    if extracted.title and "title" not in file_entries:
        file_entries["title"] = metadata.entry(extracted.title, 0.7, at, "file:title")
    meta: dict[str, Any] = {}
    meta = metadata.set_layer(
        meta,
        "file",
        file_entries,
        {k: metadata.entry(v, 0.95, at, "file") for k, v in extracted.extra.items()},
    )
    path_fields, path_extra = apply_path_rules(f.path, rules, at)
    meta = metadata.set_layer(meta, "path", path_fields, path_extra)
    rx_fields, rx_extra = apply_regex_rules(extracted.text, rules, at)
    meta = metadata.set_layer(meta, "regex", rx_fields, rx_extra)

    with store.transaction() as tx:
        tx.delete_document(f.id)
        doc_id = tx.insert_document(f.id, metadata.effective(meta), meta)
        tx.insert_chunks(doc_id, chunks)
        tx.set_status(f.id, Status.EXTRACTED, extracted_at=True, error=None)
    return Status.EXTRACTED


# CMD-10
def embed_chunks(store: WriteStore, embedder: Embedder, batch: int, file_id: int) -> int:
    """Embed one batch. Returns the number of chunks still without an embedding."""
    with store.transaction() as tx:
        f = tx.get_file(file_id, lock=True)
        if f.status == Status.DONE:
            return 0
        tx.set_status(
            f.id,
            check_transition(f.status, Status.EMBEDDING),
            claimed_at=f.status != Status.EMBEDDING,
        )
        rows = tx.chunks_without_embedding(f.id, batch)
    if rows:
        vectors = embedder.embed([text for _, text in rows])
        if len(vectors) != len(rows):
            raise PermanentError("embed_mismatch", f"{len(rows)} texts, {len(vectors)} vectors")
    with store.transaction() as tx:
        if rows:
            tx.set_embeddings([(cid, vec) for (cid, _), vec in zip(rows, vectors, strict=True)])
        remaining = tx.count_chunks_without_embedding(f.id)
        if remaining == 0:
            tx.set_status(f.id, Status.DONE, done_at=True)
    return remaining


# CMD-13
def mark_failed(store: WriteStore, file_id: int, stage: str, error: str, attempts: int) -> None:
    with store.transaction() as tx:
        tx.set_status(file_id, Status.FAILED, stage=stage, error=error[:2000], attempts=attempts)

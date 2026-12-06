"""ADP-17: DBOS workflows and steps (WF-01 to WF-04). Each step calls one command handler."""

from __future__ import annotations

import os
import socket
import threading
from collections.abc import Callable
from typing import Any, ParamSpec, TypeVar

import structlog
from dbos import DBOS, DBOSConfig

from docstore.adapters.wiring import Container
from docstore.application import commands
from docstore.config import Settings, get_settings
from docstore.ports.errors import TransientError

log = structlog.get_logger()

MAX_ATTEMPTS = int(os.environ.get("MAX_ATTEMPTS", "3"))
PAUSE_POLL_S = 10
SCAN_PAGE = 1000
APP_VERSION = "docstore-1"

_container: Container | None = None


def container() -> Container:
    global _container  # noqa: PLW0603  (one container per worker process)
    if _container is None:
        _container = Container(get_settings())
    return _container


def _transient(exc: BaseException) -> bool:
    return isinstance(exc, TransientError)


P = ParamSpec("P")
R = TypeVar("R")


def _retrying(name: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    return DBOS.step(
        name=name,
        retries_allowed=True,
        max_attempts=MAX_ATTEMPTS,
        interval_seconds=2.0,
        backoff_rate=2.0,
        should_retry=_transient,
    )


# ---- steps ----------------------------------------------------------------


@DBOS.step(name="stage_paused")
def stage_paused_step(stage: str) -> bool:
    return commands.stage_paused(container().write_store, stage)


def wait_while_paused(stage: str) -> None:
    """WF-01.4: sleep durably while the stage is paused."""
    while stage_paused_step(stage):
        DBOS.sleep(PAUSE_POLL_S)


@_retrying("walk_and_record")
def walk_and_record_step(scan_id: int) -> dict[str, int]:
    c = container()
    with c.write_store.transaction() as tx:
        scan = tx.get_scan(scan_id)
        source = tx.get_source(scan["source_id"])
    totals = {"n_new": 0, "n_changed": 0, "n_unchanged": 0}
    page = []
    for stat in c.sources[source.kind].walk(source):
        page.append(stat)
        if len(page) >= SCAN_PAGE:
            for k, v in commands.record_scan_batch(c.write_store, scan_id, source.id, page).items():
                totals[k] += v
            page = []
    if page:
        for k, v in commands.record_scan_batch(c.write_store, scan_id, source.id, page).items():
            totals[k] += v
    return totals


@_retrying("enqueue_page")
def enqueue_page_step(scan_id: int, after_key: str, budget: int | None) -> tuple[str | None, int]:
    c = container()
    return commands.enqueue_new_files(c.write_store, c.queue, scan_id, after_key, budget)


@DBOS.step(name="scan_budget")
def scan_budget_step(scan_id: int) -> int | None:
    with container().write_store.transaction() as tx:
        value = tx.get_scan(scan_id)["sample_bytes"]
    return int(value) if value is not None else None


@DBOS.step(name="finish_scan")
def finish_scan_step(scan_id: int) -> None:
    commands.finish_scan(container().write_store, scan_id)


@_retrying("extract")
def extract_step(file_id: int) -> str:
    c = container()
    return commands.extract_file(
        c.write_store, c.sources, c.extractors, c.tokenizer, c.rules, c.ingest, file_id
    )


@_retrying("enqueue_embed")
def enqueue_embed_step(file_id: int) -> None:
    c = container()
    with c.write_store.transaction() as tx:
        f = tx.get_file(file_id)
    c.queue.enqueue("embed", [file_id], f"embed:{file_id}:{f.sha256}:{f.retry}", "embed")


@_retrying("embed_batch")
def embed_step(file_id: int) -> int:
    c = container()
    return commands.embed_chunks(c.write_store, c.embedder, c.ingest.embed_batch, file_id)


@DBOS.step(name="mark_failed")
def mark_failed_step(file_id: int, stage: str, error: str) -> None:
    commands.mark_failed(container().write_store, file_id, stage, error, MAX_ATTEMPTS)


def _error_text(exc: BaseException) -> str:
    inner = exc.__cause__ or exc
    return f"{type(inner).__name__}: {inner}"


# ---- workflows -------------------------------------------------------------


@DBOS.workflow(name="scan")
def scan_workflow(scan_id: int) -> dict[str, Any]:
    """WF-02."""
    wait_while_paused("scan")
    counts = walk_and_record_step(scan_id)
    budget = scan_budget_step(scan_id)
    key: str | None = ""
    queued = 0
    while key is not None:
        left = None if budget is None else budget - queued
        if left is not None and left <= 0:
            break
        key, n = enqueue_page_step(scan_id, key, left)
        queued += n
    finish_scan_step(scan_id)
    log.info("scan_finished", scan_id=scan_id, queued_bytes=queued, **counts)
    return {**counts, "queued_bytes": queued}


@DBOS.workflow(name="file")
def file_workflow(file_id: int) -> str:
    """WF-03."""
    wait_while_paused("extract")
    try:
        result = extract_step(file_id)
    except Exception as exc:  # WF-01.2: permanent error or retries exhausted
        mark_failed_step(file_id, "extract", _error_text(exc))
        log.warning("extract_failed", file_id=file_id, error=_error_text(exc))
        return "failed"
    if result == "extracted":
        enqueue_embed_step(file_id)
    return result


@DBOS.workflow(name="embed")
def embed_workflow(file_id: int) -> str:
    """WF-04: one step per batch until the file is done."""
    while True:
        wait_while_paused("embed")
        try:
            remaining = embed_step(file_id)
        except Exception as exc:
            mark_failed_step(file_id, "embed", _error_text(exc))
            log.warning("embed_failed", file_id=file_id, error=_error_text(exc))
            return "failed"
        if remaining == 0:
            return "done"


# ---- process setup ----------------------------------------------------------

QUEUES = ("scan", "extract", "embed")


def launch(settings: Settings, listen: list[str]) -> None:
    executor = settings.executor_id or f"{socket.gethostname()}-{'-'.join(listen)}"
    config: DBOSConfig = {
        "name": "docstore",
        "system_database_url": settings.dbos_system_database_url,
        "executor_id": executor,
        "application_version": APP_VERSION,
    }
    DBOS(config=config)
    DBOS.listen_queues(listen)
    DBOS.launch()
    concurrency = {
        "scan": settings.queue_concurrency_scan,
        "extract": settings.queue_concurrency_extract,
        "embed": settings.queue_concurrency_embed,
    }
    for name in QUEUES:
        DBOS.register_queue(name, worker_concurrency=concurrency[name])
    log.info("worker_started", executor_id=executor, queues=listen)


def run_worker(settings: Settings, listen: list[str]) -> None:
    unknown = set(listen) - set(QUEUES)
    if unknown:
        raise ValueError(f"unknown queues: {sorted(unknown)}")
    launch(settings, listen)
    threading.Event().wait()

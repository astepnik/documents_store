"""Integration: the DBOS workers process a scan end to end (WF-01 to WF-04)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from docstore.adapters.outbound.pg_write import PgWriteStore
from docstore.adapters.outbound.queue import DbosWorkQueue
from docstore.application import commands
from docstore.config import get_settings


@pytest.fixture(scope="module")
def dbos_worker(db_env: dict[str, str]) -> Iterator[None]:
    from dbos import DBOS

    from docstore.adapters.inbound import workflows

    workflows.launch(get_settings(), ["scan", "extract", "embed"])
    yield
    DBOS.destroy(destroy_registry=False)


def wait_idle(url: str, source_id: int, timeout: float = 90) -> dict[str, int]:
    deadline = time.monotonic() + timeout
    counts: dict[str, int] = {}
    while time.monotonic() < deadline:
        with psycopg.connect(url) as conn:
            counts = dict(
                conn.execute(
                    "SELECT status, count(*) FROM files WHERE source_id = %s GROUP BY status",
                    (source_id,),
                ).fetchall()
            )
            running = conn.execute(
                "SELECT count(*) FROM scans WHERE source_id = %s AND finished_at IS NULL",
                (source_id,),
            ).fetchone()
        busy = sum(counts.get(s, 0) for s in ("new", "extracting", "extracted", "embedding"))
        if counts and not busy and running and running[0] == 0:
            return counts
        time.sleep(0.5)
    raise AssertionError(f"not idle after {timeout}s: {counts}")


def test_scan_runs_through_workers(
    dbos_worker: None, db_env: dict[str, str], tmp_path: Path
) -> None:
    from tests.corpus import build

    build(tmp_path, salt="workflows")
    store = PgWriteStore(db_env["DATABASE_URL_RW"])
    queue = DbosWorkQueue(db_env["DBOS_SYSTEM_DATABASE_URL"])
    try:
        from docstore.adapters.outbound.local_source import LocalSource

        sid = commands.register_source(
            store, {"local": LocalSource()}, "wf", "local", str(tmp_path)
        )
        commands.start_scan(store, queue, sid)
        counts = wait_idle(db_env["DATABASE_URL_RW"], sid)
        assert counts == {"done": 6, "skipped": 3}  # 2 docx, 2 pdf, 2 eml; scan, copy, .doc

        # Pausing extract holds new work in `new`; resuming lets it finish.
        commands.set_stage_paused(store, "extract", True)
        (tmp_path / "Mail/2016/extra.eml").write_bytes(
            (tmp_path / "Mail/2016/settlement.eml").read_bytes().replace(b"50,000", b"60,000")
        )
        commands.start_scan(store, queue, sid)
        time.sleep(4)
        with psycopg.connect(db_env["DATABASE_URL_RW"]) as conn:
            row = conn.execute(
                "SELECT status FROM files WHERE path = 'Mail/2016/extra.eml'"
            ).fetchone()
        assert row == ("new",)
        commands.set_stage_paused(store, "extract", False)
        assert wait_idle(db_env["DATABASE_URL_RW"], sid)["done"] == 7
    finally:
        queue.destroy()
        store.close()

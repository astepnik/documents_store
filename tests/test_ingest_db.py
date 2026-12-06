"""Integration: commands and queries against the real Postgres, without DBOS (MOD-02.2)."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import psycopg
import pytest

from docstore.adapters.wiring import Container
from docstore.application import commands, queries
from docstore.application.queries import SearchArgs
from docstore.config import Settings


class RecordingQueue:
    def __init__(self) -> None:
        self.items: list[tuple[str, list[Any], str, str]] = []

    def enqueue(self, workflow: str, args: Sequence[Any], workflow_id: str, queue: str) -> None:
        if all(i[2] != workflow_id for i in self.items):  # same ID twice does nothing
            self.items.append((workflow, list(args), workflow_id, queue))


@pytest.fixture(scope="module")
def c(db_env: dict[str, str]) -> Iterator[Container]:
    container = Container(Settings())  # type: ignore[call-arg]
    container._queue = RecordingQueue()
    yield container
    container.write_store.close()
    container.read_store.close()


def run_scan(
    c: Container, source_id: int, sample_bytes: int | None = None
) -> tuple[int, list[int]]:
    q = c.queue
    assert isinstance(q, RecordingQueue)
    q.items.clear()
    scan_id = commands.start_scan(c.write_store, q, source_id, sample_bytes)
    with c.write_store.transaction() as tx:
        source = tx.get_source(source_id)
    stats = list(c.sources["local"].walk(source))
    commands.record_scan_batch(c.write_store, scan_id, source_id, stats)
    key: str | None = ""
    queued = 0
    while key is not None:
        left = None if sample_bytes is None else sample_bytes - queued
        if left is not None and left <= 0:
            break
        key, n = commands.enqueue_new_files(c.write_store, q, scan_id, key, left)
        queued += n
    commands.finish_scan(c.write_store, scan_id)
    return scan_id, [i[1][0] for i in q.items if i[0] == "file"]


def process(c: Container, file_ids: list[int]) -> dict[int, str]:
    out = {}
    for fid in file_ids:
        result = commands.extract_file(
            c.write_store, c.sources, c.extractors, c.tokenizer, c.rules, c.ingest, fid
        )
        if result == "extracted":
            while commands.embed_chunks(c.write_store, c.embedder, 2, fid):
                pass
        out[fid] = result
    return out


def file_rows(c: Container) -> dict[str, dict[str, Any]]:
    with c.write_store.transaction() as tx:
        rows = tx.c.execute("SELECT * FROM files ORDER BY path").fetchall()  # type: ignore[attr-defined]
    return {r["path"]: r for r in rows}


@pytest.fixture(scope="module")
def ingested(c: Container, corpus: Path) -> dict[str, Any]:
    source_id = commands.register_source(c.write_store, c.sources, "archive", "local", str(corpus))
    scan_id, file_ids = run_scan(c, source_id)
    results = process(c, file_ids)
    return {"source_id": source_id, "scan_id": scan_id, "results": results}


def test_statuses_after_ingest(c: Container, ingested: dict[str, Any]) -> None:
    rows = file_rows(c)
    status = {p: r["status"] for p, r in rows.items()}
    assert status["Klienci/Beta SA/2009/faktura_123.pdf"] == "done"
    assert status["Poczta/2011/wezwanie.eml"] == "done"
    assert status["Mail/2016/settlement.eml"] == "done"
    assert status["Scans/skan_001.pdf"] == "skipped"
    assert rows["Scans/skan_001.pdf"]["error"].startswith("no_text_layer")
    assert status["Stare/pismo.doc"] == "skipped"
    assert rows["Stare/pismo.doc"]["error"] == "unsupported_type"
    # Identical files: whichever is extracted first is kept, the other points to it.
    pair = [
        rows["Klienci/Acme Sp. z o.o./2007/umowa_najmu.docx"],
        rows["Kopie/umowa_najmu_kopia.docx"],
    ]
    kept = [r for r in pair if r["status"] == "done"]
    dup = [r for r in pair if r["status"] == "skipped"]
    assert len(kept) == 1
    assert len(dup) == 1
    assert dup[0]["duplicate_of"] == kept[0]["id"]
    assert not any(p.startswith(".hidden") or "~$" in p for p in rows)
    report = queries.scan_report(c.read_store, ingested["scan_id"], 0.13, 100_000)
    assert report["scan"]["n_duplicate"] == 1
    reasons = {(s["ext"], s["reason"]): s for s in report["skipped"]}
    assert reasons[("pdf", "no_text_layer")]["pages"] == 2
    assert ("doc", "unsupported_type") in reasons
    assert report["tokens_embedded"] > 0
    assert report["extrapolation_50gb"]["embed_cost_usd"] >= 0


def test_metadata_layers(c: Container, ingested: dict[str, Any]) -> None:
    hits = queries.search(
        c.read_store, c.embedder, SearchArgs(text="FV/123/2009", mode="fulltext"), c.search_config
    )["hits"]
    doc = queries.get_document(c.read_store, hits[0]["doc_id"])
    assert doc["client"] == "Beta SA"  # path layer
    assert doc["doc_type"] == "invoice"  # regex layer
    assert doc["owner"] == "Jan Kowalski"  # PDF metadata, file layer
    assert doc["meta"]["extra"]["invoice_number"]["regex"]["value"] == "FV/123/2009"
    assert doc["meta"]["doc_date"]["path"]["precision"] == "year"
    assert {ch["page"] for ch in doc["chunks"]} == {
        1
    }  # both pages fit one chunk starting on page 1


def test_second_scan_is_noop(c: Container, ingested: dict[str, Any]) -> None:
    before = file_rows(c)
    scan_id, file_ids = run_scan(c, ingested["source_id"])
    assert file_ids == []
    with c.write_store.transaction() as tx:
        scan = tx.get_scan(scan_id)
    assert scan["n_new"] == 0
    assert scan["n_changed"] == 0
    after = file_rows(c)
    assert {p: r["status"] for p, r in before.items()} == {p: r["status"] for p, r in after.items()}


def test_search_modes(c: Container, ingested: dict[str, Any]) -> None:
    def titles(**kw: Any) -> list[str]:
        res = queries.search(c.read_store, c.embedder, SearchArgs(**kw), c.search_config)
        return [h["path"] for h in res["hits"]]

    assert "umowa_najmu" in titles(text="czynsz", mode="fulltext")[0]
    assert any(p.endswith("claim.pdf") for p in titles(text="Delta plc", mode="hybrid")[:2])
    assert titles(text="Marszalkowskiej", mode="fuzzy")  # misspelt: no Polish ł
    assert titles(text="umowa najmu lokalu", mode="vector")
    assert titles(doc_type="invoice") == ["Klienci/Beta SA/2009/faktura_123.pdf"]
    acme = titles(client="Acme")
    assert "Klienci/Acme Sp. z o.o./2008/aneks.docx" in acme
    assert all("Acme" in p or "Kopie" in p for p in acme)
    assert titles(path_prefix="Mail/") == ["Mail/2016/settlement.eml"]
    assert titles(text="najmu", mode="fulltext", path_prefix="Klienci/Acme Sp. z o.o./2008")


def test_search_falls_back_without_embeddings(c: Container, ingested: dict[str, Any]) -> None:
    from docstore.ports.errors import TransientError

    class Down:
        def embed(self, texts: Sequence[str]) -> list[list[float]]:
            raise TransientError("endpoint down")

    res = queries.search(c.read_store, Down(), SearchArgs(text="czynsz"), c.search_config)
    assert res["hits"]
    assert res["notes"][0].startswith("vector_unavailable")
    with pytest.raises(TransientError):
        queries.search(
            c.read_store, Down(), SearchArgs(text="czynsz", mode="vector"), c.search_config
        )


def test_read_and_list_path(c: Container, ingested: dict[str, Any]) -> None:
    root = queries.list_path(c.read_store, ingested["source_id"])
    names = {e["name"]: e for e in root["entries"]}
    assert names["Klienci"]["type"] == "folder"
    assert names["Klienci"]["files"] >= 3
    sub = queries.list_path(c.read_store, ingested["source_id"], "Poczta/2011")
    entry = sub["entries"][0]
    assert entry["name"] == "wezwanie.eml"
    assert entry["status"] == "done"
    doc = queries.read(c.read_store, entry["doc_id"])
    assert doc["chunks"][0]["text"].startswith("From: Piotr Lis")
    with pytest.raises(LookupError):
        queries.read(c.read_store, 999_999)


def test_read_only_role_cannot_write(db_env: dict[str, str]) -> None:
    """SC-08.2."""
    with psycopg.connect(db_env["DATABASE_URL_RO"]) as conn, pytest.raises(psycopg.Error):
        conn.execute("UPDATE files SET status = 'new'")


def test_failure_and_retry(c: Container, ingested: dict[str, Any]) -> None:
    rows = file_rows(c)
    fid = rows["Mail/2016/settlement.eml"]["id"]
    with c.write_store.transaction() as tx:
        tx.set_status(fid, "new")
    commands.mark_failed(c.write_store, fid, "extract", "boom", 3)
    status = queries.ingestion_status(c.read_store)
    assert status["counts"]["failed"] == 1
    q = c.queue
    assert isinstance(q, RecordingQueue)
    q.items.clear()
    assert commands.retry_files(c.write_store, q, None) == 1
    assert q.items[0][2].endswith(":1")  # retry number raised in the workflow ID
    assert process(c, [fid]) == {fid: "unchanged"}  # same content, already embedded
    assert file_rows(c)["Mail/2016/settlement.eml"]["status"] == "done"


def test_changed_file_is_reprocessed(c: Container, ingested: dict[str, Any], corpus: Path) -> None:
    import os

    path = corpus / "Klienci/Acme Sp. z o.o./2008/aneks.docx"
    from tests.corpus import make_docx

    make_docx(path, ["Aneks nr 1 - wersja poprawiona", "Nowy czynsz wynosi 5 500 zł."])
    st = path.stat()
    os.utime(path, (st.st_atime, st.st_mtime + 10))
    _, file_ids = run_scan(c, ingested["source_id"])
    assert len(file_ids) == 1
    assert process(c, file_ids) == {file_ids[0]: "extracted"}
    hits = queries.search(
        c.read_store, c.embedder, SearchArgs(text="poprawiona", mode="fulltext"), c.search_config
    )["hits"]
    assert hits[0]["path"].endswith("aneks.docx")


def test_pause_flag(c: Container) -> None:
    commands.set_stage_paused(c.write_store, "embed", True)
    assert queries.ingestion_status(c.read_store)["paused"] == ["embed"]
    commands.set_stage_paused(c.write_store, "embed", False)
    assert commands.stage_paused(c.write_store, "embed") is False


def test_sample_mode_budget(c: Container, corpus: Path) -> None:
    sid = commands.register_source(
        c.write_store, c.sources, "sample", "local", str(corpus / "Klienci")
    )
    _, first = run_scan(c, sid, sample_bytes=1)
    assert len(first) == 1  # budget reached after the first file in md5(path) order
    _, again = run_scan(c, sid, sample_bytes=1)
    assert again == first  # deterministic order


def test_build_vector_index(c: Container) -> None:
    with c.write_store.transaction() as tx:
        tx.c.execute(
            "UPDATE files SET status = 'done' WHERE status IN ('extracted','embedding','new')"
        )  # type: ignore[attr-defined]
    assert commands.build_vector_index(c.write_store) == "built"
    assert commands.build_vector_index(c.write_store) == "exists"
    res = queries.search(
        c.read_store, c.embedder, SearchArgs(text="umowa najmu", mode="vector"), c.search_config
    )
    assert res["hits"]

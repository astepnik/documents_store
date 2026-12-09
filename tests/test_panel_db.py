"""Integration: panel routes with basic auth, and MCP over Streamable HTTP with bearer tokens."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from docstore.adapters.inbound.panel.app import create_app
from docstore.adapters.wiring import Container
from docstore.application import commands
from docstore.config import get_settings
from tests.test_ingest_db import RecordingQueue, process, run_scan

AUTH = ("admin", "secret")
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def client(
    db_env: dict[str, str], tmp_path_factory: pytest.TempPathFactory
) -> Iterator[TestClient]:
    from tests.corpus import build

    root = tmp_path_factory.mktemp("panel")
    build(root, salt="panel")
    settings = get_settings()
    c = Container(settings)
    c._queue = RecordingQueue()
    sid = commands.register_source(c.write_store, c.sources, "panel-src", "local", str(root))
    _, ids = run_scan(c, sid)
    process(c, ids)
    with TestClient(create_app(settings, c)) as tc:
        tc.source_id = sid  # type: ignore[attr-defined]
        yield tc


def test_auth_required(client: TestClient) -> None:
    assert client.get("/").status_code == 401
    assert client.get("/", auth=("admin", "wrong")).status_code == 401
    assert client.post("/mcp/", json={}).status_code == 401
    bad = client.post("/mcp/", json={}, headers={"Authorization": "Bearer nope"})
    assert bad.status_code == 401


def test_ingestion_tab(client: TestClient) -> None:
    page = client.get("/", auth=AUTH)
    assert page.status_code == 200
    assert "panel-src" in page.text
    part = client.get("/partials/status", auth=AUTH)
    assert "Retry" in part.text or "None." in part.text
    resp = client.post("/stages/embed/pause", auth=AUTH, follow_redirects=False)
    assert resp.status_code == 303
    assert "Resume embed" in client.get("/partials/status", auth=AUTH).text
    client.post("/stages/embed/resume", auth=AUTH)


def test_search_tab_and_document(client: TestClient) -> None:
    page = client.get("/search", params={"text": "Delta plc"}, auth=AUTH)
    assert page.status_code == 200
    assert "claim.pdf" in page.text
    part = client.get(
        "/search",
        params={"text": "czynsz", "mode": "fulltext"},
        auth=AUTH,
        headers={"HX-Request": "true"},
    )
    assert "<html" not in part.text
    assert "<b>" in part.text.lower()
    bad = client.get("/search", params={"mode": "vector"}, auth=AUTH)
    assert "needs text" in bad.text
    doc_id = int(part.text.split("/documents/")[1].split('"')[0])
    doc = client.get(f"/documents/{doc_id}", auth=AUTH)
    assert doc.status_code == 200
    assert "Chunks" in doc.text
    assert "czynsz" in doc.text.lower()


def mcp(client: TestClient, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    r = client.post("/mcp/", json=body, headers={**MCP_HEADERS, "Authorization": "Bearer token-2"})
    assert r.status_code == 200, r.text
    return dict(json.loads(r.text))


def test_mcp_tools(client: TestClient) -> None:
    mcp(
        client,
        "initialize",
        {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "0"},
        },
    )
    tools = mcp(client, "tools/list")["result"]["tools"]
    assert sorted(t["name"] for t in tools) == ["list_path", "read", "search"]
    found = mcp(
        client,
        "tools/call",
        {"name": "search", "arguments": {"text": "FV/123/2009", "mode": "fulltext"}},
    )
    payload = found["result"]["structuredContent"]
    hit = payload["hits"][0]
    assert hit["path"].endswith("faktura_123.pdf")
    doc = mcp(client, "tools/call", {"name": "read", "arguments": {"doc_id": hit["doc_id"]}})
    assert "FV/123/2009" in json.dumps(doc["result"])
    listing = mcp(
        client,
        "tools/call",
        {"name": "list_path", "arguments": {"source_id": client.source_id}},  # type: ignore[attr-defined]
    )
    assert "Klienci" in json.dumps(listing["result"])
    err = mcp(client, "tools/call", {"name": "search", "arguments": {"mode": "fuzzy"}})
    assert err["result"]["isError"] is True
    assert "mode fuzzy needs text" in json.dumps(err["result"])
    missing = mcp(client, "tools/call", {"name": "read", "arguments": {"doc_id": 10**9}})
    assert missing["result"]["isError"] is True
    # The MCP layer drops unknown arguments, so a mistyped key arrives as an empty search.
    err = mcp(client, "tools/call", {"name": "search", "arguments": {"query": "FV/123/2009"}})
    assert err["result"]["isError"] is True
    assert "needs text or at least one filter" in json.dumps(err["result"])


def test_sources_listed_in_panel(client: TestClient, tmp_path: Path) -> None:
    assert "panel-src" in client.get("/", auth=AUTH).text

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from docstore.adapters.outbound.embeddings import AzureFoundryEmbedder, FakeEmbedder, TokenBucket
from docstore.adapters.outbound.extractors import (
    DocxExtractor,
    EmailExtractor,
    PdfTextExtractor,
    html_to_text,
)
from docstore.ports.errors import PermanentError, TransientError

ACME = "Klienci/Acme Sp. z o.o./2007/umowa_najmu.docx"


def test_docx(corpus: Path) -> None:
    ex = DocxExtractor().extract(corpus / ACME, "docx")
    assert "Czynsz najmu wynosi 4 500 zł" in ex.text
    assert "Wynajmujący | Acme Sp. z o.o." in ex.text  # table row flattened
    assert ex.title == "Umowa najmu - Acme"
    assert ex.file_fields["owner"] == "Anna Zielińska"


def test_pdf_pages_and_metadata(corpus: Path) -> None:
    ex = PdfTextExtractor().extract(corpus / "Klienci/Beta SA/2009/faktura_123.pdf", "pdf")
    assert [b.page for b in ex.blocks] == [1, 2]
    assert "FV/123/2009" in ex.blocks[0].text
    assert ex.title == "Faktura FV/123/2009"
    assert ex.file_fields == {"owner": "Jan Kowalski", "doc_date": "2007-03-12"}


def test_pdf_without_text_layer_is_skipped(corpus: Path) -> None:
    with pytest.raises(PermanentError) as err:
        PdfTextExtractor().extract(corpus / "Scans/skan_001.pdf", "pdf")
    assert err.value.reason == "no_text_layer"
    assert "on 2 pages" in str(err.value)


def test_pdf_corrupt(tmp_path: Path) -> None:
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    with pytest.raises(PermanentError) as err:
        PdfTextExtractor().extract(bad, "pdf")
    assert err.value.reason == "corrupt"


def test_eml_plain_with_attachment(corpus: Path) -> None:
    ex = EmailExtractor().extract(corpus / "Poczta/2011/wezwanie.eml", "eml")
    assert "wzywamy do zapłaty kwoty 4 500 zł" in ex.text
    assert ex.file_fields["doc_type"] == "email"
    assert ex.file_fields["title"] == "Wezwanie do zapłaty - Acme"
    assert ex.file_fields["doc_date"] == "2011-03-15"
    assert "piotr.lis@kancelaria.pl" in ex.file_fields["owner"]
    assert ex.extra["attachments"] == ["wezwanie.pdf"]
    assert ex.header_line is not None
    assert ex.header_line.startswith("From: Piotr Lis")


def test_eml_html_only(corpus: Path) -> None:
    ex = EmailExtractor().extract(corpus / "Mail/2016/settlement.eml", "eml")
    assert "propose to settle the claim" in ex.text
    assert "<p>" not in ex.text


def test_html_to_text() -> None:
    assert html_to_text("<p>a&amp;b</p><script>x()</script><br>c") == "a&b\n\nc"


def test_token_bucket_paces_to_quota() -> None:
    now = [0.0]
    slept: list[float] = []

    def sleep(s: float) -> None:
        slept.append(s)
        now[0] += s

    bucket = TokenBucket(1000, clock=lambda: now[0], sleep=sleep)
    bucket.acquire(600)
    bucket.acquire(300)
    assert slept == []
    bucket.acquire(300)  # 1,200 > 1,000 in the window: waits for the first call to age out
    assert now[0] >= 60
    TokenBucket(None).acquire(10**9)  # no limit configured: never waits


def test_fake_embedder_similarity() -> None:
    e = FakeEmbedder(64)
    a, b, c = e.embed(["umowa najmu lokalu", "najmu lokalu umowa", "settlement proposal"])

    def dot(x: list[float], y: list[float]) -> float:
        return sum(i * j for i, j in zip(x, y, strict=True))

    assert dot(a, b) == pytest.approx(1.0)
    assert dot(a, c) < 0.5


def _azure(handler: Callable[[httpx.Request], httpx.Response], waits: list[float]) -> Any:
    return AzureFoundryEmbedder(
        endpoint="https://example.invalid",
        deployment="emb",
        dimensions=4,
        api_version="2024-10-21",
        auth="api_key",
        api_key="k",
        tpm_limit=None,
        count_tokens=len,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=waits.append,
    )


def _ok(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    data = [
        {"object": "embedding", "index": i, "embedding": [float(i)] * body["dimensions"]}
        for i in range(len(body["input"]))
    ]
    return httpx.Response(
        200,
        json={
            "object": "list",
            "model": "emb",
            "data": list(reversed(data)),  # the service may answer out of order
            "usage": {"prompt_tokens": 7, "total_tokens": 7},
        },
    )


def test_azure_embedder_orders_results_and_counts_tokens() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _ok(request)

    e = _azure(handler, [])
    vecs = e.embed(["a", "b", "c"])
    assert vecs == [[0.0] * 4, [1.0] * 4, [2.0] * 4]
    assert e.tokens_used == 7
    assert seen[0].url.path == "/openai/deployments/emb/embeddings"
    assert seen[0].headers["api-key"] == "k"


def test_azure_embedder_waits_on_429_then_succeeds() -> None:
    calls = [0]

    def handler(request: httpx.Request) -> httpx.Response:
        calls[0] += 1
        if calls[0] == 1:
            return httpx.Response(429, headers={"retry-after": "3"}, json={"error": {}})
        return _ok(request)

    waits: list[float] = []
    assert len(_azure(handler, waits).embed(["x"])) == 1
    assert waits == [3.0]


def test_azure_embedder_gives_up_after_long_throttle() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"retry-after": "900"}, json={"error": {}})

    with pytest.raises(TransientError, match="throttled"):
        _azure(handler, []).embed(["x"])


@pytest.mark.parametrize(
    ("status", "error"),
    [(400, PermanentError), (401, TransientError), (500, TransientError)],
)
def test_azure_embedder_error_mapping(status: int, error: type[Exception]) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": "nope"}})

    with pytest.raises(error):
        _azure(handler, []).embed(["x"])

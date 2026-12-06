from __future__ import annotations

from pathlib import Path

import pytest

from docstore.adapters.outbound.embeddings import FakeEmbedder, TokenBucket
from docstore.adapters.outbound.extractors import (
    DocxExtractor,
    EmailExtractor,
    PdfTextExtractor,
    html_to_text,
)
from docstore.ports.errors import PermanentError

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
    dot = lambda x, y: sum(i * j for i, j in zip(x, y, strict=True))  # noqa: E731
    assert dot(a, b) == pytest.approx(1.0)
    assert dot(a, c) < 0.5

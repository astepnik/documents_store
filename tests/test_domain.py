from __future__ import annotations

import itertools
from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from docstore.application.queries import SearchArgs
from docstore.domain import metadata
from docstore.domain.chunking import chunk_blocks
from docstore.domain.kinds import is_ignored, kind_of
from docstore.domain.model import TextBlock
from docstore.domain.rules import RuleSet, apply_path_rules, apply_regex_rules
from docstore.domain.status import IllegalTransitionError, check_transition


def words(text: str) -> list[tuple[int, int]]:
    """Whitespace tokenizer for chunking tests."""
    out, pos = [], 0
    for w in text.split():
        start = text.index(w, pos)
        out.append((start, start + len(w)))
        pos = start + len(w)
    return out


def test_status_transitions() -> None:
    assert check_transition("new", "extracting") == "extracting"
    assert check_transition("embedding", "done") == "done"
    assert check_transition("failed", "new") == "new"
    with pytest.raises(IllegalTransitionError):
        check_transition("new", "done")
    with pytest.raises(IllegalTransitionError):
        check_transition("done", "embedding")


def test_kinds() -> None:
    assert kind_of("a/B.DOCX") == "docx"
    assert kind_of("x.pdf") == "pdf"
    assert kind_of("x.doc") == "other"
    assert is_ignored("~$lock.docx")
    assert is_ignored(".DS_Store")
    assert not is_ignored("umowa.docx")


def test_effective_value_precedence() -> None:
    at = "2026-12-06T00:00:00Z"
    meta = metadata.set_layer({}, "regex", {"client": metadata.entry("Regex Co", 0.6, at, "r")})
    meta = metadata.set_layer(meta, "path", {"client": metadata.entry("Path Co", 0.9, at, "p")})
    assert metadata.effective(meta)["client"] == "Path Co"
    meta = metadata.set_layer(meta, "file", {"client": metadata.entry("File Co", 0.95, at)})
    assert metadata.effective(meta)["client"] == "File Co"
    meta["client"]["manual"] = metadata.entry("Manual Co", 1.0, at)
    assert metadata.effective(meta)["client"] == "Manual Co"
    # Re-running a layer replaces only its own entry and leaves manual alone.
    meta = metadata.set_layer(meta, "path", {})
    assert "path" not in meta["client"]
    assert meta["client"]["manual"]["value"] == "Manual Co"
    with pytest.raises(ValueError, match="manual"):
        metadata.set_layer(meta, "manual", {})


def test_effective_parses_dates() -> None:
    meta = metadata.set_layer({}, "path", {"doc_date": metadata.entry("2007-01-01", 0.9, "t")})
    assert metadata.effective(meta)["doc_date"] == date(2007, 1, 1)


def test_path_rules(rules: RuleSet) -> None:
    fields, _ = apply_path_rules("Klienci/Acme Sp. z o.o./2007/umowa.docx", rules, "t")
    assert fields["client"]["value"] == "Acme Sp. z o.o."
    assert fields["client"]["rule"] == "clients_year"
    assert fields["doc_date"]["value"] == "2007-01-01"
    assert fields["doc_date"]["precision"] == "year"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("zawarta dnia 12 marca 2007 r.", "2007-03-12"),
        ("Data: 15.06.2009", "2009-06-15"),
        ("filed on March 3, 2015 by", "2015-03-03"),
        ("signed 4 April 2016", "2016-04-04"),
        ("ISO 2020-01-31 here", "2020-01-31"),
        ("Bad 31.02.2009 then 01.03.2009", "2009-03-01"),
    ],
)
def test_regex_dates(rules: RuleSet, text: str, expected: str) -> None:
    fields, _ = apply_regex_rules(text, rules, "t")
    assert fields["doc_date"]["value"] == expected


def test_regex_doc_type_and_ids(rules: RuleSet) -> None:
    fields, extra = apply_regex_rules("Faktura VAT nr FV/123/2009 z dnia 15.06.2009", rules, "t")
    assert fields["doc_type"]["value"] == "invoice"
    assert extra["invoice_number"]["value"] == "FV/123/2009"
    fields, extra = apply_regex_rules("Case No. HC 12/2015. Statement of claim", rules, "t")
    assert fields["doc_type"]["value"] == "court_filing"
    assert extra["case_number"]["value"] == "HC 12/2015"
    fields, _ = apply_regex_rules("UMOWA NAJMU", rules, "t")
    assert fields["doc_type"]["value"] == "contract"


def test_chunking_sizes_overlap_and_pages() -> None:
    para = " ".join(f"w{i}" for i in range(30))
    blocks = [TextBlock("\n\n".join([para] * 4), page=1), TextBlock(para, page=2)]
    chunks = chunk_blocks(blocks, words, target=70, overlap=10)
    assert [c.ord for c in chunks] == list(range(len(chunks)))
    assert all(c.tokens <= 80 for c in chunks)
    assert chunks[0].page == 1
    # Overlap: each chunk after the first starts with the last 10 words of the previous one.
    for prev, cur in itertools.pairwise(chunks):
        assert cur.text.split()[:10] == prev.text.split()[-10:]
    # Every word of the input is in some chunk.
    joined = " ".join(c.text for c in chunks)
    assert "w29" in joined


def test_chunking_splits_long_paragraph_and_adds_header() -> None:
    long = " ".join(f"t{i}" for i in range(250))
    chunks = chunk_blocks([TextBlock(long)], words, target=100, overlap=0, header="From: a")
    assert len(chunks) == 3
    assert chunks[0].text.startswith("From: a")
    assert all(c.tokens <= 102 for c in chunks)


def test_chunking_empty() -> None:
    assert chunk_blocks([TextBlock("  \n\n ")], words, 100, 10) == []


@pytest.mark.parametrize(
    "kw",
    [
        {},  # nothing to search for: an empty call must not list the whole archive
        {"text": "   "},
        {"query": "umowa"},  # unknown field, e.g. a mistyped MCP argument
        {"mode": "fuzzy"},
    ],
)
def test_search_args_rejects_empty_or_unknown(kw: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        SearchArgs(**kw)


def test_search_args_allows_filters_only() -> None:
    assert SearchArgs(doc_type="invoice").text is None

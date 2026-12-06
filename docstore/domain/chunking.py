"""Chunk boundaries (ING-06). Token counting is passed in, so this stays pure."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from docstore.domain.model import Chunk, TextBlock

Offsets = Callable[[str], list[tuple[int, int]]]

_PARA = re.compile(r"\n\s*\n")
_SENT = re.compile(r"(?<=[.!?;:])\s+")


def _split_long(text: str, offsets: Offsets, limit: int) -> list[str]:
    """Split text above `limit` tokens at sentences, then at token boundaries."""
    out: list[str] = []
    for sent in _SENT.split(text):
        spans = offsets(sent)
        if len(spans) <= limit:
            out.append(sent)
            continue
        for i in range(0, len(spans), limit):
            window = spans[i : i + limit]
            out.append(sent[window[0][0] : window[-1][1]])
    return out


def chunk_blocks(
    blocks: Sequence[TextBlock],
    offsets: Offsets,
    target: int,
    overlap: int,
    header: str | None = None,
) -> list[Chunk]:
    """Pack paragraphs into chunks of about `target` tokens with `overlap` tokens carried over."""
    units: list[tuple[int | None, str, int]] = []  # (page, text, tokens)
    for block in blocks:
        for raw in _PARA.split(block.text):
            para = raw.strip()
            if not para:
                continue
            n = len(offsets(para))
            if n <= target:
                units.append((block.page, para, n))
            else:
                for raw_piece in _split_long(para, offsets, target):
                    piece = raw_piece.strip()
                    if piece:
                        units.append((block.page, piece, len(offsets(piece))))

    chunks: list[Chunk] = []
    cur: list[str] = []
    cur_tokens = 0
    cur_page: int | None = None

    def flush() -> None:
        nonlocal cur, cur_tokens, cur_page
        if not cur:
            return
        text = "\n\n".join(cur)
        chunks.append(Chunk(ord=len(chunks), text=text, tokens=len(offsets(text)), page=cur_page))
        tail = ""
        if overlap > 0:
            spans = offsets(text)
            if len(spans) > overlap:
                tail = text[spans[-overlap][0] :].strip()
        cur = [tail] if tail else []
        cur_tokens = len(offsets(tail)) if tail else 0
        cur_page = None

    for page, text, n in units:
        if cur and cur_tokens + n > target and cur_tokens > overlap:
            flush()
        if cur_page is None:
            cur_page = page
        cur.append(text)
        cur_tokens += n
    flush()

    if header and chunks:
        first = chunks[0]
        text = f"{header}\n\n{first.text}"
        chunks[0] = Chunk(ord=0, text=text, tokens=len(offsets(text)), page=first.page)
    return chunks

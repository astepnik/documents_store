"""ADP-21: token offsets from tiktoken, matching the embedding model's encoding."""

from __future__ import annotations

import tiktoken


class TiktokenTokenizer:
    def __init__(self, encoding: str = "cl100k_base") -> None:
        self._enc = tiktoken.get_encoding(encoding)

    def offsets(self, text: str) -> list[tuple[int, int]]:
        """Character spans of each token. A token that ends inside a multi-byte
        character is mapped to the start of that character."""
        raw = text.encode("utf-8")
        char_at = [0] * (len(raw) + 1)
        pos = 0
        for i, ch in enumerate(text):
            n = len(ch.encode("utf-8"))
            for k in range(n):
                char_at[pos + k] = i
            pos += n
        char_at[len(raw)] = len(text)
        spans: list[tuple[int, int]] = []
        start = 0
        for tok in self._enc.encode(text, disallowed_special=()):
            end = start + len(self._enc.decode_single_token_bytes(tok))
            spans.append((char_at[start], char_at[min(end, len(raw))]))
            start = end
        return spans

    def count(self, text: str) -> int:
        return len(self._enc.encode(text, disallowed_special=()))

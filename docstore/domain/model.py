"""Plain data passed between layers. No I/O."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class FileStat:
    """One file as listed by a source."""

    path: str  # relative to the source root, with forward slashes
    size_bytes: int
    mtime: datetime
    remote_id: str | None = None
    etag: str | None = None
    file_props: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class TextBlock:
    text: str
    page: int | None = None


@dataclass(frozen=True)
class Extracted:
    """What an extractor returns for one file."""

    blocks: list[TextBlock]
    title: str | None = None
    # Values for the `file` metadata source: field name -> raw value.
    file_fields: dict[str, str] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)
    header_line: str | None = None  # e-mail header line prepended to the first chunk

    @property
    def text(self) -> str:
        return "\n\n".join(b.text for b in self.blocks)


@dataclass(frozen=True)
class Chunk:
    ord: int
    text: str
    tokens: int
    page: int | None = None


@dataclass(frozen=True)
class Source:
    id: int
    name: str
    kind: str
    uri: str
    settings: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FileRecord:
    id: int
    source_id: int
    path: str
    kind: str | None
    status: str
    size_bytes: int | None
    fs_mtime: datetime | None
    sha256: str | None
    etag: str | None
    remote_id: str | None
    retry: int
    attempts: int
    last_scan_id: int | None

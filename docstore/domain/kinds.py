"""File kind from the extension (ING-01.2)."""

from __future__ import annotations

from pathlib import PurePosixPath

SUPPORTED = {".docx": "docx", ".pdf": "pdf", ".eml": "eml", ".msg": "msg"}


def kind_of(path: str) -> str:
    return SUPPORTED.get(PurePosixPath(path).suffix.lower(), "other")


def is_ignored(name: str) -> bool:
    """Hidden, temporary and system files are not recorded at all."""
    return name.startswith((".", "~$")) or name.lower() in {"thumbs.db", "desktop.ini"}

"""ADP-01: a folder on the VM."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from docstore.domain.kinds import is_ignored
from docstore.domain.model import FileRecord, FileStat, Source
from docstore.ports.errors import PermanentError


class LocalSource:
    def walk(self, source: Source) -> Iterator[FileStat]:
        root = Path(source.uri)
        if not root.is_dir():
            raise PermanentError("source_unreadable", f"{root} is not a directory")
        stack = [root]
        while stack:
            folder = stack.pop()
            try:
                entries = sorted(os.scandir(folder), key=lambda e: e.name)
            except OSError:
                continue  # unreadable folder; files inside are simply not listed
            for e in entries:
                if is_ignored(e.name):
                    continue
                if e.is_dir(follow_symlinks=False):
                    stack.append(Path(e.path))
                elif e.is_file(follow_symlinks=False):
                    st = e.stat(follow_symlinks=False)
                    yield FileStat(
                        path=Path(e.path).relative_to(root).as_posix(),
                        size_bytes=st.st_size,
                        mtime=datetime.fromtimestamp(st.st_mtime, UTC),
                    )

    @contextmanager
    def fetch(self, source: Source, file: FileRecord) -> Iterator[Path]:
        root = Path(source.uri).resolve()
        path = (root / file.path).resolve()
        if not path.is_relative_to(root):
            raise PermanentError("bad_path", file.path)
        if not path.is_file():
            raise PermanentError("missing", file.path)
        yield path

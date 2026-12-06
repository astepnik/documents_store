"""ADP-12: write role. Parameterised SQL only."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from docstore.domain.model import Chunk, FileRecord, FileStat, Source
from docstore.ports.errors import TransientError

_FILE_COLS = (
    "id, source_id, path, kind, status, size_bytes, fs_mtime, sha256, etag, remote_id, "
    "retry, attempts, last_scan_id"
)

# set_status keyword -> SQL fragment. Values are always bound as parameters.
_STATUS_FIELDS = {
    "sha256": "sha256 = %(sha256)s",
    "duplicate_of": "duplicate_of = %(duplicate_of)s",
    "error": "error = %(error)s",
    "stage": "stage = %(stage)s",
    "attempts": "attempts = %(attempts)s",
}
_STATUS_FLAGS = {
    "claimed_at": "claimed_at = now()",
    "extracted_at": "extracted_at = now()",
    "done_at": "done_at = now()",
}


def vector_literal(vec: Sequence[float]) -> str:
    return "[" + ",".join(f"{v:.6g}" for v in vec) + "]"


def _file(row: dict[str, Any]) -> FileRecord:
    return FileRecord(**{k: row[k] for k in FileRecord.__dataclass_fields__})


class PgWriteTx:
    def __init__(self, conn: psycopg.Connection[dict[str, Any]]) -> None:
        self.c = conn

    def _one(self, sql: str, params: Any = None) -> dict[str, Any]:
        row = self.c.execute(sql, params).fetchone()
        if row is None:
            raise LookupError(sql.split()[0:4])
        return row

    # sources and scans
    def insert_source(self, name: str, kind: str, uri: str, settings: dict[str, Any]) -> int:
        return int(
            self._one(
                "INSERT INTO sources (name, kind, uri, settings) VALUES (%s, %s, %s, %s) "
                "RETURNING id",
                (name, kind, uri, Jsonb(settings)),
            )["id"]
        )

    def get_source(self, source_id: int) -> Source:
        r = self._one(
            "SELECT id, name, kind, uri, settings FROM sources WHERE id = %s", (source_id,)
        )
        return Source(**r)

    def insert_scan(self, source_id: int, sample_bytes: int | None) -> int:
        return int(
            self._one(
                "INSERT INTO scans (source_id, sample_bytes) VALUES (%s, %s) RETURNING id",
                (source_id, sample_bytes),
            )["id"]
        )

    def get_scan(self, scan_id: int) -> dict[str, Any]:
        return self._one("SELECT * FROM scans WHERE id = %s", (scan_id,))

    def finish_scan(self, scan_id: int) -> None:
        self.c.execute(
            "UPDATE scans SET finished_at = coalesce(finished_at, now()) WHERE id = %s", (scan_id,)
        )

    def add_scan_counts(self, scan_id: int, counts: dict[str, int]) -> None:
        cols = [k for k in ("n_new", "n_changed", "n_unchanged", "n_duplicate") if k in counts]
        if not cols:
            return
        sets = ", ".join(f"{k} = {k} + %({k})s" for k in cols)
        self.c.execute(f"UPDATE scans SET {sets} WHERE id = %(id)s", {**counts, "id": scan_id})

    # files
    def files_by_paths(self, source_id: int, paths: Sequence[str]) -> dict[str, FileRecord]:
        rows = self.c.execute(
            f"SELECT {_FILE_COLS} FROM files WHERE source_id = %s AND path = ANY(%s)",
            (source_id, list(paths)),
        ).fetchall()
        return {r["path"]: _file(r) for r in rows}

    def upsert_file(
        self,
        source_id: int,
        scan_id: int,
        stat: FileStat,
        kind: str,
        status: str,
        error: str | None,
    ) -> int:
        parent, _, filename = stat.path.rpartition("/")
        return int(
            self._one(
                """INSERT INTO files (source_id, path, parent_path, filename, kind, remote_id, etag,
                                  size_bytes, fs_mtime, status, error, last_scan_id)
               VALUES (%(s)s, %(p)s, %(pp)s, %(fn)s, %(k)s, %(rid)s, %(etag)s, %(size)s, %(mt)s,
                       %(st)s, %(err)s, %(scan)s)
               ON CONFLICT (source_id, path) DO UPDATE SET
                 kind = EXCLUDED.kind, remote_id = EXCLUDED.remote_id, etag = EXCLUDED.etag,
                 size_bytes = EXCLUDED.size_bytes, fs_mtime = EXCLUDED.fs_mtime,
                 status = EXCLUDED.status, error = EXCLUDED.error, stage = NULL, attempts = 0,
                 last_scan_id = EXCLUDED.last_scan_id, updated_at = now()
               RETURNING id""",
                {
                    "s": source_id,
                    "p": stat.path,
                    "pp": parent or None,
                    "fn": filename,
                    "k": kind,
                    "rid": stat.remote_id,
                    "etag": stat.etag,
                    "size": stat.size_bytes,
                    "mt": stat.mtime,
                    "st": status,
                    "err": error,
                    "scan": scan_id,
                },
            )["id"]
        )

    def touch_file(self, file_id: int, scan_id: int) -> None:
        self.c.execute("UPDATE files SET last_scan_id = %s WHERE id = %s", (scan_id, file_id))

    def next_new_files(
        self, source_id: int, after_key: str, limit: int
    ) -> list[tuple[str, FileRecord]]:
        rows = self.c.execute(
            f"""SELECT md5(path) AS key, {_FILE_COLS} FROM files
                WHERE source_id = %s AND status = 'new' AND md5(path) > %s
                ORDER BY md5(path) LIMIT %s""",
            (source_id, after_key, limit),
        ).fetchall()
        return [(r["key"], _file(r)) for r in rows]

    def get_file(self, file_id: int, lock: bool = False) -> FileRecord:
        suffix = " FOR UPDATE" if lock else ""
        return _file(self._one(f"SELECT {_FILE_COLS} FROM files WHERE id = %s{suffix}", (file_id,)))

    def set_status(self, file_id: int, status: str, **fields: Any) -> None:
        sets = ["status = %(status)s", "updated_at = now()"]
        for key, value in fields.items():
            if key in _STATUS_FIELDS:
                sets.append(_STATUS_FIELDS[key])
            elif key in _STATUS_FLAGS:
                if value:
                    sets.append(_STATUS_FLAGS[key])
            else:
                raise ValueError(f"unknown field {key}")
        params = {**fields, "status": str(status), "id": file_id}
        self.c.execute(f"UPDATE files SET {', '.join(sets)} WHERE id = %(id)s", params)

    def find_duplicate(self, sha256: str, exclude_file_id: int) -> int | None:
        # Serialise concurrent checks of the same hash for the rest of this transaction.
        self.c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (sha256,))
        row = self.c.execute(
            """SELECT id FROM files WHERE sha256 = %s AND id <> %s AND status <> 'failed'
               AND duplicate_of IS NULL ORDER BY id LIMIT 1""",
            (sha256, exclude_file_id),
        ).fetchone()
        return int(row["id"]) if row else None

    # documents and chunks
    def document_id(self, file_id: int) -> int | None:
        row = self.c.execute("SELECT id FROM documents WHERE file_id = %s", (file_id,)).fetchone()
        return int(row["id"]) if row else None

    def document_complete(self, file_id: int) -> bool:
        row = self._one(
            """SELECT count(c.id) AS n, count(c.id) FILTER (WHERE c.emb IS NULL) AS missing
               FROM documents d LEFT JOIN chunks c ON c.doc_id = d.id WHERE d.file_id = %s""",
            (file_id,),
        )
        return bool(row["n"]) and row["missing"] == 0

    def delete_document(self, file_id: int) -> None:
        self.c.execute("DELETE FROM documents WHERE file_id = %s", (file_id,))

    def insert_document(self, file_id: int, columns: dict[str, Any], meta: dict[str, Any]) -> int:
        return int(
            self._one(
                """INSERT INTO documents (file_id, title, doc_type, doc_date, client, owner, meta)
               VALUES (%(f)s, %(title)s, %(doc_type)s, %(doc_date)s, %(client)s, %(owner)s, %(meta)s)
               RETURNING id""",
                {"f": file_id, **columns, "meta": Jsonb(meta)},
            )["id"]
        )

    def insert_chunks(self, doc_id: int, chunks: Sequence[Chunk]) -> None:
        with self.c.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (doc_id, ord, page, text, tokens) VALUES (%s, %s, %s, %s, %s)",
                [(doc_id, c.ord, c.page, c.text.replace("\x00", ""), c.tokens) for c in chunks],
            )

    def chunks_without_embedding(self, file_id: int, limit: int) -> list[tuple[int, str]]:
        rows = self.c.execute(
            """SELECT c.id, c.text FROM chunks c JOIN documents d ON d.id = c.doc_id
               WHERE d.file_id = %s AND c.emb IS NULL ORDER BY c.ord LIMIT %s""",
            (file_id, limit),
        ).fetchall()
        return [(r["id"], r["text"]) for r in rows]

    def set_embeddings(self, rows: Sequence[tuple[int, list[float]]]) -> None:
        with self.c.cursor() as cur:
            cur.executemany(
                "UPDATE chunks SET emb = %s::halfvec WHERE id = %s",
                [(vector_literal(v), cid) for cid, v in rows],
            )

    def count_chunks_without_embedding(self, file_id: int) -> int:
        return int(
            self._one(
                """SELECT count(*) AS n FROM chunks c JOIN documents d ON d.id = c.doc_id
               WHERE d.file_id = %s AND c.emb IS NULL""",
                (file_id,),
            )["n"]
        )

    # control
    def set_stage_paused(self, stage: str, paused: bool) -> None:
        self.c.execute(
            "UPDATE stage_control SET paused = %s, updated_at = now() WHERE stage = %s",
            (paused, stage),
        )

    def stage_paused(self, stage: str) -> bool:
        return bool(
            self._one("SELECT paused FROM stage_control WHERE stage = %s", (stage,))["paused"]
        )

    def failed_file_ids(self, file_id: int | None) -> list[int]:
        rows = self.c.execute(
            "SELECT id FROM files WHERE status = 'failed' AND (%(id)s::bigint IS NULL OR id = %(id)s) "
            "ORDER BY id",
            {"id": file_id},
        ).fetchall()
        return [r["id"] for r in rows]

    def reset_for_retry(self, file_id: int) -> FileRecord:
        return _file(
            self._one(
                f"""UPDATE files SET status = 'new', attempts = 0, error = NULL, stage = NULL,
                  retry = retry + 1, updated_at = now()
                WHERE id = %s AND status = 'failed' RETURNING {_FILE_COLS}""",
                (file_id,),
            )
        )

    def vector_index_exists(self) -> bool:
        return (
            self.c.execute(
                "SELECT 1 FROM pg_indexes WHERE indexname = 'chunks_emb_hnsw'"
            ).fetchone()
            is not None
        )

    def embed_backlog(self) -> int:
        return int(
            self._one("SELECT count(*) AS n FROM files WHERE status IN ('extracted', 'embedding')")[
                "n"
            ]
        )


class PgWriteStore:
    def __init__(self, dsn: str, owner_dsn: str | None = None, max_size: int = 8) -> None:
        self.pool: ConnectionPool[psycopg.Connection[dict[str, Any]]] = ConnectionPool(
            dsn,
            min_size=1,
            max_size=max_size,
            open=True,
            kwargs={"row_factory": dict_row, "autocommit": False},
            connection_class=psycopg.Connection[dict[str, Any]],
        )
        self.owner_dsn = owner_dsn

    @contextmanager
    def transaction(self) -> Iterator[PgWriteTx]:
        try:
            with self.pool.connection() as conn, conn.transaction():
                yield PgWriteTx(conn)
        except psycopg.OperationalError as exc:
            raise TransientError(f"database: {exc}") from exc

    def build_vector_index(self, maintenance_work_mem: str = "2GB") -> None:
        """CMD-07 needs the table owner and runs outside a transaction (CONCURRENTLY)."""
        if not self.owner_dsn:
            raise ValueError("DATABASE_URL_OWNER is needed to build the vector index")
        with psycopg.connect(self.owner_dsn, autocommit=True) as conn:
            conn.execute(
                "SELECT set_config('maintenance_work_mem', %s, false)", (maintenance_work_mem,)
            )
            conn.execute("SET max_parallel_maintenance_workers = 4")
            conn.execute("""CREATE INDEX CONCURRENTLY IF NOT EXISTS chunks_emb_hnsw ON chunks
                            USING hnsw (emb halfvec_cosine_ops) WITH (m = 16, ef_construction = 64)""")

    def close(self) -> None:
        self.pool.close()

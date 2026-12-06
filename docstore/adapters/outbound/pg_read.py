"""ADP-13: read-only role. Each query is one parameterised statement shaped for its read."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from docstore.adapters.outbound.pg_write import vector_literal
from docstore.ports.errors import TransientError
from docstore.ports.protocols import SearchFilters

# QRY-01.1: filters first. Every search statement starts with this CTE.
_CANDIDATES = """
WITH cand AS (
  SELECT d.id AS doc_id
  FROM documents d JOIN files f ON f.id = d.file_id
  WHERE f.status = 'done'
    AND (%(doc_type)s::text IS NULL OR d.doc_type = %(doc_type)s)
    AND (%(client)s::text IS NULL OR %(client)s <%% d.client)
    AND (%(date_from)s::date IS NULL OR d.doc_date >= %(date_from)s)
    AND (%(date_to)s::date IS NULL OR d.doc_date <= %(date_to)s)
    AND (%(prefix)s::text IS NULL OR f.path LIKE %(prefix)s)
)"""


def _like_prefix(prefix: str | None) -> str | None:
    if not prefix:
        return None
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return escaped + "%"


def _filters(f: SearchFilters) -> dict[str, Any]:
    return {
        "doc_type": f.doc_type,
        "client": f.client,
        "date_from": f.date_from,
        "date_to": f.date_to,
        "prefix": _like_prefix(f.path_prefix),
    }


Ranked = list[tuple[int, int, float]]


class PgReadStore:
    def __init__(self, dsn: str, client_similarity: float = 0.4, max_size: int = 8) -> None:
        self.pool: ConnectionPool[psycopg.Connection[dict[str, Any]]] = ConnectionPool(
            dsn,
            min_size=1,
            max_size=max_size,
            open=True,
            kwargs={"row_factory": dict_row, "autocommit": False},
            connection_class=psycopg.Connection[dict[str, Any]],
        )
        self.client_similarity = client_similarity

    @contextmanager
    def _conn(self) -> Iterator[psycopg.Connection[dict[str, Any]]]:
        try:
            with self.pool.connection() as conn, conn.transaction():
                conn.execute("SET TRANSACTION READ ONLY")
                conn.execute(
                    "SELECT set_config('pg_trgm.word_similarity_threshold', %s, true)",
                    (str(self.client_similarity),),
                )
                yield conn
        except psycopg.OperationalError as exc:
            raise TransientError(f"database: {exc}") from exc

    def _ranked(self, sql: str, params: dict[str, Any], setup: Sequence[str] = ()) -> Ranked:
        with self._conn() as c:
            for stmt in setup:
                c.execute(stmt)
            rows = c.execute(sql, params).fetchall()
        return [(r["doc_id"], r["ord"], float(r["score"])) for r in rows]

    # QRY-01.2
    def search_fulltext(self, text: str, filters: SearchFilters, pool: int) -> Ranked:
        sql = (
            _CANDIDATES
            + """
        SELECT c.doc_id, c.ord, ts_rank_cd(c.tsv, q) AS score
        FROM chunks c, websearch_to_tsquery('simple', %(text)s) q
        WHERE c.tsv @@ q AND c.doc_id IN (SELECT doc_id FROM cand)
        ORDER BY score DESC, c.doc_id, c.ord LIMIT %(pool)s"""
        )
        return self._ranked(sql, {**_filters(filters), "text": text, "pool": pool})

    # QRY-01.3
    def search_vector(self, vector: list[float], filters: SearchFilters, pool: int) -> Ranked:
        sql = (
            _CANDIDATES
            + """
        SELECT c.doc_id, c.ord, 1 - (c.emb <=> %(q)s::halfvec) AS score
        FROM chunks c
        WHERE c.emb IS NOT NULL AND c.doc_id IN (SELECT doc_id FROM cand)
        ORDER BY c.emb <=> %(q)s::halfvec LIMIT %(pool)s"""
        )
        setup = (
            "SELECT set_config('hnsw.iterative_scan', 'relaxed_order', true)",
            "SELECT set_config('hnsw.ef_search', '100', true)",
        )
        return self._ranked(
            sql, {**_filters(filters), "q": vector_literal(vector), "pool": pool}, setup
        )

    # QRY-01.4
    def search_fuzzy(self, text: str, filters: SearchFilters, limit: int) -> Ranked:
        sql = (
            _CANDIDATES
            + """,
        ch AS (
          SELECT DISTINCT ON (c.doc_id) c.doc_id, c.ord, word_similarity(%(text)s, c.text) AS s
          FROM chunks c
          WHERE %(text)s <%% c.text AND c.doc_id IN (SELECT doc_id FROM cand)
          ORDER BY c.doc_id, s DESC
        ),
        names AS (
          SELECT d.id AS doc_id, 0 AS ord,
                 greatest(similarity(f.filename, %(text)s), coalesce(similarity(d.client, %(text)s), 0)) AS s
          FROM documents d JOIN files f ON f.id = d.file_id
          WHERE d.id IN (SELECT doc_id FROM cand) AND (f.filename %% %(text)s OR d.client %% %(text)s)
        )
        SELECT doc_id, (array_agg(ord ORDER BY s DESC))[1] AS ord, max(s) AS score
        FROM (SELECT * FROM ch UNION ALL SELECT * FROM names) u
        GROUP BY doc_id ORDER BY score DESC, doc_id LIMIT %(limit)s"""
        )
        return self._ranked(sql, {**_filters(filters), "text": text, "limit": limit})

    # QRY-01.6
    def search_filters_only(self, filters: SearchFilters, limit: int) -> Ranked:
        sql = (
            _CANDIDATES
            + """
        SELECT d.id AS doc_id, 0 AS ord, 0.0 AS score
        FROM documents d WHERE d.id IN (SELECT doc_id FROM cand)
        ORDER BY d.doc_date DESC NULLS LAST, d.id LIMIT %(limit)s"""
        )
        return self._ranked(sql, {**_filters(filters), "limit": limit})

    # QRY-01.7
    def hits(self, pairs: Sequence[tuple[int, int]], text: str | None) -> dict[int, dict[str, Any]]:
        if not pairs:
            return {}
        sql = """
        SELECT d.id AS doc_id, f.path, f.filename, d.title, d.doc_type, d.doc_date, d.client, d.owner,
               c.page,
               CASE WHEN %(text)s::text IS NOT NULL AND c.tsv @@ websearch_to_tsquery('simple', %(text)s)
                    THEN ts_headline('simple', c.text, websearch_to_tsquery('simple', %(text)s),
                                     'MaxFragments=2, MaxWords=30, MinWords=10')
                    ELSE left(c.text, 300) END AS snippet
        FROM unnest(%(docs)s::bigint[], %(ords)s::int[]) AS p(doc_id, ord)
        JOIN documents d ON d.id = p.doc_id
        JOIN files f ON f.id = d.file_id
        LEFT JOIN chunks c ON c.doc_id = p.doc_id AND c.ord = p.ord"""
        with self._conn() as c:
            rows = c.execute(
                sql, {"docs": [d for d, _ in pairs], "ords": [o for _, o in pairs], "text": text}
            ).fetchall()
        return {r["doc_id"]: {k: v for k, v in r.items() if k != "doc_id"} for r in rows}

    # QRY-02
    def read(self, doc_id: int, chunk_from: int, chunk_to: int) -> dict[str, Any] | None:
        with self._conn() as c:
            doc = c.execute(
                """SELECT d.id AS doc_id, f.path, f.filename, d.title, d.doc_type, d.doc_date,
                          d.client, d.owner, (SELECT count(*) FROM chunks WHERE doc_id = d.id) AS n_chunks
                   FROM documents d JOIN files f ON f.id = d.file_id WHERE d.id = %s""",
                (doc_id,),
            ).fetchone()
            if doc is None:
                return None
            doc["chunks"] = c.execute(
                """SELECT ord, page, text FROM chunks WHERE doc_id = %s AND ord BETWEEN %s AND %s
                   ORDER BY ord""",
                (doc_id, chunk_from, chunk_to),
            ).fetchall()
        return doc

    # QRY-03
    def list_path(
        self, source_id: int, prefix: str, cursor: str | None, limit: int
    ) -> dict[str, Any]:
        sql = """
        SELECT name, is_dir, count(*) AS files, min(status) AS status, min(file_id) AS file_id,
               min(doc_id) AS doc_id
        FROM (
          SELECT split_part(substr(f.path, %(n)s + 1), '/', 1) AS name,
                 strpos(substr(f.path, %(n)s + 1), '/') > 0 AS is_dir,
                 f.status, f.id AS file_id, d.id AS doc_id
          FROM files f LEFT JOIN documents d ON d.file_id = f.id
          WHERE f.source_id = %(s)s AND f.path LIKE %(like)s
        ) x
        WHERE %(cursor)s::text IS NULL OR name > %(cursor)s
        GROUP BY name, is_dir ORDER BY name LIMIT %(limit)s"""
        with self._conn() as c:
            rows = c.execute(
                sql,
                {
                    "n": len(prefix),
                    "s": source_id,
                    "like": _like_prefix(prefix) or "%",
                    "cursor": cursor,
                    "limit": limit + 1,
                },
            ).fetchall()
        more = len(rows) > limit
        rows = rows[:limit]
        entries = [
            {"name": r["name"], "type": "folder", "files": r["files"]}
            if r["is_dir"]
            else {
                "name": r["name"],
                "type": "file",
                "status": r["status"],
                "file_id": r["file_id"],
                "doc_id": r["doc_id"],
            }
            for r in rows
        ]
        return {"prefix": prefix, "entries": entries, "cursor": rows[-1]["name"] if more else None}

    # QRY-04
    def ingestion_status(self) -> dict[str, Any]:
        with self._conn() as c:
            counts = {
                r["status"]: r["n"]
                for r in c.execute(
                    "SELECT status, count(*) AS n FROM files GROUP BY status"
                ).fetchall()
            }
            paused = [
                r["stage"]
                for r in c.execute(
                    "SELECT stage FROM stage_control WHERE paused ORDER BY stage"
                ).fetchall()
            ]
            scans = c.execute(
                """SELECT s.id, src.name AS source, s.started_at, s.sample_bytes, s.n_new, s.n_changed,
                          s.n_unchanged, s.n_duplicate
                   FROM scans s JOIN sources src ON src.id = s.source_id
                   WHERE s.finished_at IS NULL ORDER BY s.id"""
            ).fetchall()
            rate = (
                c.execute(
                    """SELECT count(*) FILTER (WHERE extracted_at > now() - interval '1 hour') AS files_extracted,
                          coalesce(sum(size_bytes) FILTER (WHERE extracted_at > now() - interval '1 hour'), 0)
                            / 1048576.0 AS mb_extracted,
                          count(*) FILTER (WHERE done_at > now() - interval '1 hour') AS files_done
                   FROM files"""
                ).fetchone()
                or {}
            )
            chunks = c.execute(
                """SELECT count(*) AS n FROM chunks c JOIN documents d ON d.id = c.doc_id
                   JOIN files f ON f.id = d.file_id WHERE f.done_at > now() - interval '1 hour'"""
            ).fetchone()
            in_progress = c.execute(
                """SELECT id, path, status, now() - claimed_at AS age FROM files
                   WHERE status IN ('extracting', 'embedding') ORDER BY claimed_at LIMIT 20"""
            ).fetchall()
        waiting_extract = counts.get("new", 0) + counts.get("extracting", 0)
        waiting_embed = counts.get("extracted", 0) + counts.get("embedding", 0)
        fe, fd = rate.get("files_extracted", 0), rate.get("files_done", 0)
        return {
            "counts": counts,
            "paused": paused,
            "active_scans": scans,
            "last_hour": {
                **rate,
                "mb_extracted": round(float(rate.get("mb_extracted", 0)), 1),
                "chunks_embedded": chunks["n"] if chunks else 0,
            },
            "eta_hours": {
                "extract": round(waiting_extract / fe, 1) if fe else None,
                "embed": round(waiting_embed / fd, 1) if fd else None,
            },
            "in_progress": in_progress,
        }

    def failed_files(self, offset: int, limit: int) -> list[dict[str, Any]]:
        with self._conn() as c:
            return c.execute(
                """SELECT id, path, stage, error, attempts, updated_at FROM files
                   WHERE status = 'failed' ORDER BY updated_at DESC, id OFFSET %s LIMIT %s""",
                (offset, limit),
            ).fetchall()

    # QRY-05
    def get_document(self, doc_id: int) -> dict[str, Any] | None:
        with self._conn() as c:
            doc = c.execute(
                """SELECT d.id AS doc_id, d.title, d.doc_type, d.doc_date, d.client, d.owner, d.meta,
                          f.id AS file_id, f.path, f.filename, f.kind, f.size_bytes, f.sha256, f.status,
                          s.name AS source
                   FROM documents d JOIN files f ON f.id = d.file_id JOIN sources s ON s.id = f.source_id
                   WHERE d.id = %s""",
                (doc_id,),
            ).fetchone()
            if doc is None:
                return None
            doc["chunks"] = c.execute(
                "SELECT ord, page, tokens, text FROM chunks WHERE doc_id = %s ORDER BY ord LIMIT 200",
                (doc_id,),
            ).fetchall()
        return doc

    # QRY-06
    def list_sources(self) -> list[dict[str, Any]]:
        with self._conn() as c:
            return c.execute(
                """SELECT src.id, src.name, src.kind, src.uri, s.id AS last_scan_id, s.started_at,
                          s.finished_at, s.n_new, s.n_changed, s.n_unchanged, s.n_duplicate
                   FROM sources src
                   LEFT JOIN LATERAL (SELECT * FROM scans WHERE source_id = src.id ORDER BY id DESC LIMIT 1) s
                     ON true
                   ORDER BY src.id"""
            ).fetchall()

    # ING-10.3
    def scan_report(self, scan_id: int) -> dict[str, Any]:
        with self._conn() as c:
            scan = c.execute("SELECT * FROM scans WHERE id = %s", (scan_id,)).fetchone()
            if scan is None:
                raise LookupError(f"scan {scan_id} not found")
            by_status = {
                r["status"]: r["n"]
                for r in c.execute(
                    "SELECT status, count(*) AS n FROM files WHERE last_scan_id = %s GROUP BY status",
                    (scan_id,),
                ).fetchall()
            }
            skipped = c.execute(
                """SELECT coalesce(lower(substring(filename from '\\.([^./]+)$')), '(none)') AS ext,
                          split_part(coalesce(error, ''), ':', 1) AS reason, count(*) AS n,
                          sum(substring(error from 'on (\\d+) pages')::int) AS pages
                   FROM files WHERE last_scan_id = %s AND status = 'skipped'
                   GROUP BY 1, 2 ORDER BY n DESC""",
                (scan_id,),
            ).fetchall()
            t = c.execute(
                """SELECT coalesce(sum(f.size_bytes) FILTER (WHERE f.extracted_at IS NOT NULL), 0)
                            / 1048576.0 AS mb_extracted,
                          count(*) FILTER (WHERE f.extracted_at IS NOT NULL) AS files_extracted,
                          extract(epoch FROM max(f.extracted_at) - %s) / 3600 AS extract_hours,
                          extract(epoch FROM max(f.done_at) - min(f.extracted_at)) / 3600 AS embed_hours
                   FROM files f WHERE f.last_scan_id = %s""",
                (scan["started_at"], scan_id),
            ).fetchone()
            tok = c.execute(
                """SELECT coalesce(sum(c.tokens), 0) AS tokens, count(c.id) AS chunks
                   FROM files f JOIN documents d ON d.file_id = f.id JOIN chunks c ON c.doc_id = d.id
                   WHERE f.last_scan_id = %s AND c.emb IS NOT NULL""",
                (scan_id,),
            ).fetchone()
            db = c.execute("SELECT pg_database_size(current_database()) AS b").fetchone()
        if t is None or tok is None or db is None:
            raise LookupError("aggregate returned no row")
        embed_minutes = float(t["embed_hours"] or 0) * 60
        return {
            "scan": scan,
            "files_by_status": by_status,
            "skipped": skipped,
            "mb_extracted": round(float(t["mb_extracted"]), 1),
            "files_extracted": t["files_extracted"],
            "extract_hours": float(t["extract_hours"]) if t["extract_hours"] else None,
            "extract_mb_per_hour": round(float(t["mb_extracted"]) / float(t["extract_hours"]), 1)
            if t["extract_hours"]
            else None,
            "tokens_embedded": int(tok["tokens"]),
            "chunks_embedded": int(tok["chunks"]),
            "tokens_per_minute": round(int(tok["tokens"]) / embed_minutes)
            if embed_minutes
            else None,
            "db_bytes": int(db["b"]),
        }

    def close(self) -> None:
        self.pool.close()

# Data model

One database, `docstore`. The DDL here is authoritative and is applied from `schema/001_init.sql` and `schema/002_roles.sql` ([ADR-13](decisions.md#adr-13)). It starts from the handoff schema; changes are listed per table.

<a id="tbl-01"></a>
### TBL-01 sources

```sql
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE sources (
  id          bigserial PRIMARY KEY,
  name        text NOT NULL UNIQUE,
  kind        text NOT NULL CHECK (kind IN ('local', 's3')),
  uri         text NOT NULL,                -- /data/archive or s3://bucket/prefix
  settings    jsonb NOT NULL DEFAULT '{}',  -- e.g. {"endpoint_url": "..."}
  created_at  timestamptz NOT NULL DEFAULT now()
);
```

- <a id="tbl-01-1"></a>**TBL-01.1** New table. The handoff needs it for the Sources tab ([F-01](../features.md#f-01)).

<a id="tbl-02"></a>
### TBL-02 scans

```sql
CREATE TABLE scans (
  id            bigserial PRIMARY KEY,
  source_id     bigint NOT NULL REFERENCES sources(id),
  sample_bytes  bigint,                       -- null means a full scan
  started_at    timestamptz NOT NULL DEFAULT now(),
  finished_at   timestamptz,
  n_new         int NOT NULL DEFAULT 0,
  n_changed     int NOT NULL DEFAULT 0,
  n_unchanged   int NOT NULL DEFAULT 0,
  n_duplicate   int NOT NULL DEFAULT 0
);
```

- <a id="tbl-02-1"></a>**TBL-02.1** New table. It feeds the new, changed and unchanged counts of the Sources tab ([QRY-06](application.md#qry-06)) and the sample report ([ING-10](ingestion.md#ing-10)).

<a id="tbl-03"></a>
### TBL-03 files

```sql
CREATE TABLE files (
  id            bigserial PRIMARY KEY,
  source_id     bigint NOT NULL REFERENCES sources(id),
  path          text NOT NULL,                -- relative to the source root
  parent_path   text,
  filename      text,
  kind          text,                         -- pdf | docx | txt | eml | msg | other
  size_bytes    bigint,
  fs_mtime      timestamptz,
  sha256        text,
  status        text NOT NULL DEFAULT 'new' CHECK (status IN
                  ('new','extracting','extracted','needs_ocr','embedding','done','failed','skipped')),
  stage         text,                         -- stage of the last error
  error         text,
  attempts      int NOT NULL DEFAULT 0,
  duplicate_of  bigint REFERENCES files(id),
  last_scan_id  bigint REFERENCES scans(id),
  claimed_at    timestamptz,                  -- start of the current in-progress status
  extracted_at  timestamptz,
  done_at       timestamptz,
  updated_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (source_id, path)
);
CREATE INDEX ON files (status);
CREATE INDEX ON files (sha256);
CREATE INDEX ON files (path text_pattern_ops);            -- path_prefix filter
CREATE INDEX ON files USING gin (filename gin_trgm_ops);  -- fuzzy file name
CREATE INDEX ON files (extracted_at);
CREATE INDEX ON files (done_at);                          -- throughput
```

- <a id="tbl-03-1"></a>**TBL-03.1** Changes from the handoff: `path` is unique per source; `mime` became `kind` from the extension ([ING-03](ingestion.md#ing-03)); added `source_id`, `stage`, `duplicate_of`, `last_scan_id`, `extracted_at` and `done_at`; added the path and file-name indexes the handoff notes ask for.
- <a id="tbl-03-2"></a>**TBL-03.2** The status values and their transitions are owned by [STS-01](#sts-01).

<a id="tbl-04"></a>
### TBL-04 documents

```sql
CREATE TABLE documents (
  id              bigserial PRIMARY KEY,
  file_id         bigint NOT NULL UNIQUE REFERENCES files(id) ON DELETE CASCADE,
  title           text,
  doc_type        text,
  doc_date        date,
  client          text,
  owner           text,
  summary         text,
  meta            jsonb NOT NULL DEFAULT '{}',  -- per-field annotations, see "Annotations" below
  enrich_version  text,                          -- prompt version last applied
  updated_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON documents (doc_date);
CREATE INDEX ON documents (doc_type);
CREATE INDEX ON documents USING gin (client gin_trgm_ops);
CREATE INDEX ON documents USING gin (meta);
```

- <a id="tbl-04-1"></a>**TBL-04.1** One document per file in the PoC (`UNIQUE (file_id)`). Containers that hold many documents are an open question ([OQ-01](../plan.md#oq-01)).
- <a id="tbl-04-2"></a>**TBL-04.2** The columns `title` to `summary` hold the effective values ([META-02](#meta-02)). Added `enrich_version` and `updated_at`.

<a id="tbl-05"></a>
### TBL-05 chunks

```sql
CREATE TABLE chunks (
  id      bigserial PRIMARY KEY,
  doc_id  bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  ord     int NOT NULL,
  page    int,                                   -- first page of the chunk, PDFs only
  text    text NOT NULL,
  tokens  int NOT NULL,
  tsv     tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
  emb     halfvec(1024),                         -- bge-m3
  UNIQUE (doc_id, ord)
);
CREATE INDEX ON chunks USING gin (tsv);
CREATE INDEX ON chunks USING gin (text gin_trgm_ops);  -- fuzzy mode; its size is a known risk
CREATE INDEX ON chunks (doc_id) WHERE emb IS NULL;     -- embedding work list
-- Built once after the bulk load by BuildVectorIndex, never before:
-- CREATE INDEX CONCURRENTLY chunks_emb_hnsw ON chunks
--   USING hnsw (emb halfvec_cosine_ops) WITH (m = 16, ef_construction = 64);
```

- <a id="tbl-05-1"></a>**TBL-05.1** Changes from the handoff: `tsv` is a generated column, so it can never be stale; added `page`, `tokens`, `UNIQUE (doc_id, ord)`, the trigram index and the partial index on missing embeddings.
- <a id="tbl-05-2"></a>**TBL-05.2** `halfvec` needs pgvector 0.7 or later. Filtered vector search relies on iterative index scans, which need 0.8 or later ([QRY-01.3](application.md#qry-01-3)). Check the image version in [STEP-01](../plan.md#step-01).

<a id="tbl-06"></a>
### TBL-06 stage_control

```sql
CREATE TABLE stage_control (
  stage       text PRIMARY KEY CHECK (stage IN ('scan','extract','ocr','embed','enrich')),
  paused      boolean NOT NULL DEFAULT false,
  updated_at  timestamptz NOT NULL DEFAULT now()
);
INSERT INTO stage_control (stage) VALUES ('scan'),('extract'),('ocr'),('embed'),('enrich');
```

- <a id="tbl-06-1"></a>**TBL-06.1** New table. It backs pause and resume per stage ([WF-01.4](ingestion.md#wf-01-4)).

<a id="tbl-07"></a>
### TBL-07 DBOS system database

- <a id="tbl-07-1"></a>**TBL-07.1** DBOS keeps workflow and queue state in its own database, `docstore_dbos`, on the same Postgres instance. DBOS creates and migrates it on first launch. It is owned by `docstore_rw`.
- <a id="tbl-07-2"></a>**TBL-07.2** Application code never reads DBOS tables with SQL; it uses the DBOS client ([ADP-14](overview.md#adp-14)). The database is not copied to the serving VM ([DEP-02.2](overview.md#dep-02-2)).

<a id="tbl-08"></a>
### TBL-08 Roles and grants

```sql
-- schema/002_roles.sql (roles are created by the postgres init script)
GRANT SELECT ON sources, scans, files, documents, chunks, stage_control TO docstore_ro;
GRANT SELECT, INSERT, UPDATE, DELETE
  ON sources, scans, files, documents, chunks, stage_control TO docstore_rw;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO docstore_rw;
ALTER ROLE docstore_ro SET default_transaction_read_only = on;
```

- <a id="tbl-08-1"></a>**TBL-08.1** Which component uses which role is owned by [XC-02](overview.md#xc-02).

<a id="tbl-09"></a>
### TBL-09 schema_migrations

```sql
CREATE TABLE schema_migrations (
  version     text PRIMARY KEY,               -- file name, e.g. 001_init.sql
  applied_at  timestamptz NOT NULL DEFAULT now()
);
```

- <a id="tbl-09-1"></a>**TBL-09.1** Used by the migration runner ([ADR-13](decisions.md#adr-13)).

## File status

<a id="sts-01"></a>
### STS-01 File status lifecycle

```mermaid
stateDiagram-v2
  [*] --> new
  new --> extracting
  extracting --> extracted
  extracting --> needs_ocr
  extracting --> skipped
  extracting --> failed
  needs_ocr --> extracting: OCR run
  extracted --> embedding
  embedding --> done
  embedding --> failed
  failed --> new: retry
  done --> new: content changed
  skipped --> new: content changed
```

- <a id="sts-01-1"></a>**STS-01.1** `new`: recorded, waiting. `extracting` and `embedding`: in progress. `extracted`: chunks written, embeddings pending. `needs_ocr`: no usable text layer. `done`: every chunk embedded. `failed`: attempts exhausted or a permanent error. `skipped`: duplicate, unsupported type or no text.
- <a id="sts-01-2"></a>**STS-01.2** A domain function checks every transition; an illegal one raises an error. Every transition updates `updated_at`; entering an in-progress status sets `claimed_at`.
- <a id="sts-01-3"></a>**STS-01.3** After a crash, DBOS resumes the workflow, so no sweeper resets stuck rows ([WF-01.3](ingestion.md#wf-01-3)). The Ingestion tab shows how long each in-progress file has been in its status.

## Annotations

<a id="meta-01"></a>
### META-01 Shape of `documents.meta`

```json
{
  "client":   {"path":  {"value": "Acme", "confidence": 0.9, "rule": "clients_year", "at": "2026-12-06T10:00:00Z"},
               "llm":   {"value": "Acme Sp. z o.o.", "confidence": 0.7, "model": "...", "prompt_version": "enrich-v1", "at": "..."}},
  "doc_date": {"path":  {"value": "2007-01-01", "precision": "year", "confidence": 0.9, "rule": "clients_year", "at": "..."},
               "regex": {"value": "2007-03-12", "confidence": 0.6, "rule": "date_pl", "at": "..."}},
  "extra":    {"invoice_number": {"regex": {"value": "FV/12/2007", "confidence": 0.8, "rule": "invoice_no", "at": "..."}}}
}
```

- <a id="meta-01-1"></a>**META-01.1** Fields: `title`, `doc_type`, `doc_date`, `client`, `owner`, `summary`. Other values, such as invoice numbers or e-mail senders, go under `extra` and are searchable through the `meta` GIN index only.
- <a id="meta-01-2"></a>**META-01.2** Each field holds one entry per source. Sources: `manual`, `file` (file properties and e-mail headers), `path` ([LAY-01](ingestion.md#lay-01)), `regex` ([LAY-02](ingestion.md#lay-02)) and `llm` ([LAY-03](ingestion.md#lay-03)).
- <a id="meta-01-3"></a>**META-01.3** Every entry has `value`, `confidence` from 0 to 1, and `at`. `manual` entries have confidence 1. Rule-based entries add `rule`; LLM entries add `model` and `prompt_version`.
- <a id="meta-01-4"></a>**META-01.4** A layer that runs again replaces only its own entry for each field.

<a id="meta-02"></a>
### META-02 Effective value

- <a id="meta-02-1"></a>**META-02.1** A field's column value is the entry of the highest-ranked source present: `manual`, then `file`, then `path`, then `regex`, then `llm`.
- <a id="meta-02-2"></a>**META-02.2** A domain function computes the columns from `meta`. Every command that changes `meta` calls it in the same transaction.
- <a id="meta-02-3"></a>**META-02.3** Automatic layers never write or delete `manual` entries. Only [CMD-05](application.md#cmd-05) does.

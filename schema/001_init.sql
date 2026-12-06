-- Application schema. Applied once by `docstore migrate`; never edit after it has run.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE sources (
  id          bigserial PRIMARY KEY,
  name        text NOT NULL UNIQUE,
  kind        text NOT NULL CHECK (kind IN ('local', 'sharepoint')),
  uri         text NOT NULL,
  settings    jsonb NOT NULL DEFAULT '{}',
  sync_state  jsonb NOT NULL DEFAULT '{}',
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE scans (
  id            bigserial PRIMARY KEY,
  source_id     bigint NOT NULL REFERENCES sources(id),
  sample_bytes  bigint,
  started_at    timestamptz NOT NULL DEFAULT now(),
  finished_at   timestamptz,
  n_new         int NOT NULL DEFAULT 0,
  n_changed     int NOT NULL DEFAULT 0,
  n_unchanged   int NOT NULL DEFAULT 0,
  n_duplicate   int NOT NULL DEFAULT 0
);

CREATE TABLE files (
  id            bigserial PRIMARY KEY,
  source_id     bigint NOT NULL REFERENCES sources(id),
  path          text NOT NULL,
  parent_path   text,
  filename      text,
  kind          text,
  remote_id     text,
  etag          text,
  size_bytes    bigint,
  fs_mtime      timestamptz,
  sha256        text,
  status        text NOT NULL DEFAULT 'new' CHECK (status IN
                  ('new','extracting','extracted','embedding','done','failed','skipped')),
  stage         text,
  error         text,
  attempts      int NOT NULL DEFAULT 0,
  retry         int NOT NULL DEFAULT 0,      -- raised by RetryFiles; part of the workflow ID
  duplicate_of  bigint REFERENCES files(id),
  last_scan_id  bigint REFERENCES scans(id),
  claimed_at    timestamptz,
  extracted_at  timestamptz,
  done_at       timestamptz,
  updated_at    timestamptz NOT NULL DEFAULT now(),
  UNIQUE (source_id, path)
);
CREATE INDEX ON files (status);
CREATE INDEX ON files (sha256);
CREATE INDEX ON files (source_id, remote_id);
CREATE INDEX ON files (path text_pattern_ops);
CREATE INDEX ON files USING gin (filename gin_trgm_ops);
CREATE INDEX ON files (extracted_at);
CREATE INDEX ON files (done_at);
CREATE INDEX ON files (source_id, md5(path)) WHERE status = 'new';  -- sample-mode order

CREATE TABLE documents (
  id          bigserial PRIMARY KEY,
  file_id     bigint NOT NULL UNIQUE REFERENCES files(id) ON DELETE CASCADE,
  title       text,
  doc_type    text,
  doc_date    date,
  client      text,
  owner       text,
  meta        jsonb NOT NULL DEFAULT '{}',
  updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON documents (doc_date);
CREATE INDEX ON documents (doc_type);
CREATE INDEX ON documents USING gin (client gin_trgm_ops);
CREATE INDEX ON documents USING gin (meta);

CREATE TABLE chunks (
  id      bigserial PRIMARY KEY,
  doc_id  bigint NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  ord     int NOT NULL,
  page    int,
  text    text NOT NULL,
  tokens  int NOT NULL,
  tsv     tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED,
  emb     halfvec(1024),
  UNIQUE (doc_id, ord)
);
CREATE INDEX ON chunks USING gin (tsv);
CREATE INDEX ON chunks USING gin (text gin_trgm_ops);
CREATE INDEX ON chunks (doc_id) WHERE emb IS NULL;

CREATE TABLE stage_control (
  stage       text PRIMARY KEY CHECK (stage IN ('scan','extract','embed')),
  paused      boolean NOT NULL DEFAULT false,
  updated_at  timestamptz NOT NULL DEFAULT now()
);
INSERT INTO stage_control (stage) VALUES ('scan'),('extract'),('embed');

# Architecture overview

## Principles

| ID | Principle |
|---|---|
| <a id="prn-01"></a>PRN-01 | One Postgres does everything: pgvector for vectors, `tsvector` for full text, `pg_trgm` for fuzzy match, btree and `jsonb` for metadata. No second search or vector store ([ADR-01](decisions.md#adr-01)). |
| <a id="prn-02"></a>PRN-02 | Postgres is also the job queue, through DBOS queues whose state lives in Postgres. No Redis, Celery or queue service ([ADR-02](decisions.md#adr-02)). |
| <a id="prn-03"></a>PRN-03 | Everything is resumable and idempotent. Re-running ingestion never duplicates data, and files are deduplicated by `sha256` ([WF-01.1](ingestion.md#wf-01-1), [ING-02](ingestion.md#ing-02)). |
| <a id="prn-04"></a>PRN-04 | The LLM never writes SQL. It only fills in arguments of fixed, parameterised functions ([QRY-01](application.md#qry-01), [MCP-01](application.md#mcp-01)). |
| <a id="prn-05"></a>PRN-05 | Read and write database roles are separate: queries use the read-only role, commands the write role ([ARCH-03](#arch-03), [XC-02](#xc-02)). |
| <a id="prn-06"></a>PRN-06 | Keep it lightweight: one compose file, a few small Python services, no frontend build step. |
| <a id="prn-07"></a>PRN-07 | Every annotation records its source and confidence, so enrichment can be re-run selectively ([META-01](data-model.md#meta-01)). |

## Hexagon

<a id="arch-01"></a>
### ARCH-01 Map

```mermaid
flowchart LR
  subgraph inbound[Inbound adapters]
    panel[Panel HTTP]
    mcp[MCP server]
    wf[DBOS workflows]
    cli[CLI]
  end
  subgraph core[Core]
    app[Commands and queries]
    dom[Domain]
  end
  subgraph outbound[Outbound adapters]
    rw[(Postgres write role)]
    ro[(Postgres read-only role)]
    tei[TEI embeddings]
    llm[LLM endpoint]
    src[Local path or S3]
    ext[Extractors and OCR]
  end
  panel --> app
  mcp --> app
  wf --> app
  cli --> app
  app --> dom
  app -->|ports| rw
  app -->|ports| ro
  app -->|ports| tei
  app -->|ports| llm
  app -->|ports| src
  app -->|ports| ext
```

Inbound adapters are [ADP-15](#adp-15) to [ADP-18](#adp-18); outbound adapters are [ADP-01](#adp-01) to [ADP-14](#adp-14); ports are [PORT-01](#port-01) to [PORT-09](#port-09).

<a id="arch-02"></a>
### ARCH-02 Layers and dependency rule

- <a id="arch-02-1"></a>**ARCH-02.1** Domain: pure Python with no I/O. It holds the file status rules ([STS-01](data-model.md#sts-01)), the effective-value rule ([META-02](data-model.md#meta-02)), path and regex rule evaluation ([LAY-01](ingestion.md#lay-01), [LAY-02](ingestion.md#lay-02)) and chunk boundary logic ([ING-06](ingestion.md#ing-06)).
- <a id="arch-02-2"></a>**ARCH-02.2** Application: command and query handlers. They depend only on the domain and on ports.
- <a id="arch-02-3"></a>**ARCH-02.3** Ports: Python `Protocol` classes ([PORT-01](#port-01) to [PORT-09](#port-09)).
- <a id="arch-02-4"></a>**ARCH-02.4** Adapters: implement ports or drive handlers. Only adapters import I/O libraries.
- <a id="arch-02-5"></a>**ARCH-02.5** Imports point inward only. An `import-linter` contract in the test suite enforces this.

<a id="arch-03"></a>
### ARCH-03 Commands and queries

- <a id="arch-03-1"></a>**ARCH-03.1** A command changes state. It runs on the write role through [PORT-07](#port-07), in one transaction, and is idempotent.
- <a id="arch-03-2"></a>**ARCH-03.2** A query only reads. It runs on the read-only role through [PORT-08](#port-08) and may use SQL shaped for the read.
- <a id="arch-03-3"></a>**ARCH-03.3** This is not full CQRS: one database, no separate read store, no event sourcing and no replay.
- <a id="arch-03-4"></a>**ARCH-03.4** Inbound adapters call handlers only, never repositories or SQL directly.

## Services

All services except postgres and tei run the same `docstore` image with different entrypoints.

| ID | Service | Runs | Role | Profile |
|---|---|---|---|---|
| <a id="svc-01"></a>SVC-01 | `postgres` | `pgvector/pgvector:pg17` | App database `docstore` and DBOS system database `docstore_dbos` | all |
| <a id="svc-02"></a>SVC-02 | `tei` | `ghcr.io/huggingface/text-embeddings-inference`, model `BAAI/bge-m3` | Embeddings for ingestion and queries | all |
| <a id="svc-03"></a>SVC-03 | `panel` | `docstore panel` | Web panel, HTTP API, MCP at `/mcp`, DBOS client for enqueueing | all |
| <a id="svc-04"></a>SVC-04 | `extract-worker` | `docstore worker --queues scan,extract,ocr` | Scan, extraction, OCR, chunking, path and regex metadata | ingest |
| <a id="svc-05"></a>SVC-05 | `embed-worker` | `docstore worker --queues embed` | Embeddings through TEI | ingest |
| <a id="svc-06"></a>SVC-06 | `enrich-worker` | `docstore worker --queues enrich` | Optional LLM enrichment | enrich |
| <a id="svc-07"></a>SVC-07 | `migrate` | `docstore migrate` | One-shot: applies schema and grants, then exits | all |
| <a id="svc-08"></a>SVC-08 | `llm` | vLLM OpenAI-compatible server, or none when an external endpoint is used | Enrichment and, later, chat | llm (later) |

- <a id="svc-02-1"></a>**SVC-02.1** The `ingest` profile uses the GPU image tag. The `serve` profile uses the CPU tag of the same image, because query embedding needs no GPU ([DEP-02](#dep-02)).
- <a id="svc-02-2"></a>**SVC-02.2** Ollama is not used for embeddings ([ADR-05](decisions.md#adr-05)).

## Ports

| ID | Port | Methods (sketch) | Adapters |
|---|---|---|---|
| <a id="port-01"></a>PORT-01 | `SourceStore` | `walk(root) -> Iterator[FileStat]`, `open(path) -> BinaryIO` | [ADP-01](#adp-01), [ADP-02](#adp-02) |
| <a id="port-02"></a>PORT-02 | `TextExtractor` | `extract(path, kind) -> Extracted` (pages, title, header fields, `has_text_layer`) | [ADP-03](#adp-03), [ADP-04](#adp-04), [ADP-05](#adp-05), [ADP-06](#adp-06), [ADP-07](#adp-07) |
| <a id="port-03"></a>PORT-03 | `OcrEngine` | `ocr(path) -> Path` (a PDF with a text layer) | [ADP-08](#adp-08) |
| <a id="port-04"></a>PORT-04 | `Tokenizer` | `offsets(text) -> list[tuple[int, int]]` | [ADP-09](#adp-09) |
| <a id="port-05"></a>PORT-05 | `Embedder` | `embed(texts) -> list[list[float]]` | [ADP-10](#adp-10) |
| <a id="port-06"></a>PORT-06 | `LlmClient` | `complete_json(messages, schema) -> dict` | [ADP-11](#adp-11) |
| <a id="port-07"></a>PORT-07 | `WriteStore` | Unit of work on the write role, with one repository per table | [ADP-12](#adp-12) |
| <a id="port-08"></a>PORT-08 | `ReadStore` | Read-only query methods | [ADP-13](#adp-13) |
| <a id="port-09"></a>PORT-09 | `WorkQueue` | `enqueue(workflow, args, workflow_id, queue)` | [ADP-14](#adp-14) |

## Adapters

| ID | Adapter | Implementation |
|---|---|---|
| <a id="adp-01"></a>ADP-01 | `LocalSource` | `os.scandir`, recursive; path relative to the source root. |
| <a id="adp-02"></a>ADP-02 | `S3Source` | `boto3` with a configurable `endpoint_url`; no provider-specific features. |
| <a id="adp-03"></a>ADP-03 | `PdfTextExtractor` | `pdftotext -layout` from poppler, page by page. |
| <a id="adp-04"></a>ADP-04 | `DocxExtractor` | `python-docx` paragraphs and tables; title from core properties. |
| <a id="adp-05"></a>ADP-05 | `EmailExtractor` | Standard-library `email` for `.eml`, `extract-msg` for `.msg`: headers, text body (HTML stripped when no text part), attachment names. |
| <a id="adp-06"></a>ADP-06 | `PlainTextExtractor` | `charset-normalizer` to detect the encoding. |
| <a id="adp-07"></a>ADP-07 | `DoclingExtractor` | Later and optional: Docling for layout-heavy PDFs and tables, switched on per source. |
| <a id="adp-08"></a>ADP-08 | `TesseractOcr` | OCRmyPDF with Tesseract, languages `pol+eng`. |
| <a id="adp-09"></a>ADP-09 | `Bge3Tokenizer` | `tokenizers` with the bge-m3 `tokenizer.json` baked into the image. |
| <a id="adp-10"></a>ADP-10 | `TeiEmbedder` | `httpx` POST to `/embed` with `truncate: true`; normalised vectors. |
| <a id="adp-11"></a>ADP-11 | `OpenAICompatLlm` | `openai` SDK with `base_url`, model from config, JSON-schema response format. |
| <a id="adp-12"></a>ADP-12 | `PgWriteStore` | `psycopg` 3 pool as `docstore_rw`; parameterised SQL only. |
| <a id="adp-13"></a>ADP-13 | `PgReadStore` | `psycopg` 3 pool as `docstore_ro`. |
| <a id="adp-14"></a>ADP-14 | `DbosWorkQueue` | DBOS client enqueue with deterministic workflow IDs ([WF-01.1](ingestion.md#wf-01-1)). |
| <a id="adp-15"></a>ADP-15 | Panel | FastAPI routes, Jinja templates and HTMX partials ([ADR-09](decisions.md#adr-09)). |
| <a id="adp-16"></a>ADP-16 | MCP | Official `mcp` Python SDK, FastMCP, mounted in the panel ([MCP-01](application.md#mcp-01)). |
| <a id="adp-17"></a>ADP-17 | Workflows | DBOS workflow and step functions that call command handlers ([WF-01](ingestion.md#wf-01)). |
| <a id="adp-18"></a>ADP-18 | CLI | Typer commands: `migrate`, `source add`, `scan`, `enrich`, `build-index`, `report`, `worker`, `panel`. |

## Modules

<a id="mod-01"></a>
### MOD-01 Layout

```text
docstore/
  domain/          status.py  metadata.py  rules.py  chunking.py
  application/     commands/  queries/  dto.py
  ports/           protocols.py  errors.py
  adapters/
    outbound/      sources.py  extractors.py  ocr.py  tokenizer.py  tei.py  llm.py  pg_write.py  pg_read.py  queue.py
    inbound/       panel/ (app.py, templates/, static/htmx.min.js)  mcp.py  workflows.py  cli.py
  config.py
schema/            001_init.sql  002_roles.sql
rules/             path_rules.yaml  regex_rules.yaml
tests/
compose.yaml
```

<a id="mod-02"></a>
### MOD-02 Tests

- <a id="mod-02-1"></a>**MOD-02.1** Domain unit tests; port contract tests with in-memory fakes.
- <a id="mod-02-2"></a>**MOD-02.2** Integration tests against the compose Postgres, including the read-only role test of [SC-08.2](../success-criteria.md#sc-08-2).
- <a id="mod-02-3"></a>**MOD-02.3** A fixture corpus of at least 30 known Polish and English documents for [SC-05](../success-criteria.md#sc-05).
- <a id="mod-02-4"></a>**MOD-02.4** The `import-linter` contract of [ARCH-02.5](#arch-02-5).

<a id="mod-03"></a>
### MOD-03 Dependencies

- <a id="mod-03-1"></a>**MOD-03.1** Python 3.12, managed with `uv`, versions pinned in the lock file: `fastapi`, `jinja2`, `psycopg[pool]`, `dbos`, `mcp`, `httpx`, `openai`, `boto3`, `python-docx`, `extract-msg`, `charset-normalizer`, `tokenizers`, `ocrmypdf`, `typer`, `pyyaml`, `structlog`. HTMX is a vendored static file.
- <a id="mod-03-2"></a>**MOD-03.2** System packages in the image: `poppler-utils`, `tesseract-ocr` with Polish and English data.

## Cross-cutting

<a id="xc-01"></a>
### XC-01 Authentication

- <a id="xc-01-1"></a>**XC-01.1** Panel: HTTP basic auth on every route, with `PANEL_USER` and a bcrypt `PANEL_PASSWORD_HASH`. Placing the panel behind a VPN or an authenticating reverse proxy is also acceptable. It is never exposed publicly without authentication.
- <a id="xc-01-2"></a>**XC-01.2** MCP: bearer tokens from `MCP_TOKENS`, compared in constant time. Basic auth does not apply to `/mcp`.
- <a id="xc-01-3"></a>**XC-01.3** TLS ends at a reverse proxy. Compose services listen only on the private network or localhost.

<a id="xc-02"></a>
### XC-02 Database roles

- <a id="xc-02-1"></a>**XC-02.1** `docstore_owner` owns the schema and runs migrations ([SVC-07](#svc-07)).
- <a id="xc-02-2"></a>**XC-02.2** `docstore_rw` is used by workers and by command handlers. It also owns the DBOS system database.
- <a id="xc-02-3"></a>**XC-02.3** `docstore_ro` is used by every query and by the MCP server.
- <a id="xc-02-4"></a>**XC-02.4** The panel keeps two connection pools. A command handler gets only the write pool; a query handler gets only the read-only pool. Grants are in [TBL-08](data-model.md#tbl-08).

<a id="xc-03"></a>
### XC-03 Configuration

- <a id="xc-03-1"></a>**XC-03.1** Environment variables from one `.env` file per profile. Values below are starting defaults.

  | Key | Default | Used by |
  |---|---|---|
  | `DATABASE_URL_RW`, `DATABASE_URL_RO`, `DBOS_SYSTEM_DATABASE_URL` | none | [ADP-12](#adp-12), [ADP-13](#adp-13), [ADP-17](#adp-17) |
  | `TEI_URL`, `EMBED_BATCH` | `http://tei:80`, `32` | [ADP-10](#adp-10) |
  | `CHUNK_TOKENS`, `CHUNK_OVERLAP` | `500`, `50` | [ING-06](ingestion.md#ing-06) |
  | `MAX_ATTEMPTS` | `3` | [WF-01.2](ingestion.md#wf-01-2) |
  | `QUEUE_CONCURRENCY_*` | see [WF-01](ingestion.md#wf-01) | [WF-01](ingestion.md#wf-01) |
  | `OCR_MIN_CHARS_PER_PAGE` | `20` | [ING-05](ingestion.md#ing-05) |
  | `SEARCH_POOL`, `RRF_K`, `CLIENT_SIMILARITY` | `100`, `60`, `0.4` | [QRY-01](application.md#qry-01) |
  | `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, `PROMPT_VERSION` | none | [LLM-01](ingestion.md#llm-01) |
  | `PANEL_USER`, `PANEL_PASSWORD_HASH`, `MCP_TOKENS` | none | [XC-01](#xc-01) |

<a id="xc-04"></a>
### XC-04 Logging and progress

- <a id="xc-04-1"></a>**XC-04.1** `structlog` JSON logs carry `file_id`, `doc_id`, `workflow_id` and `stage`.
- <a id="xc-04-2"></a>**XC-04.2** The panel reads progress from the database ([QRY-04](application.md#qry-04)), never from logs.

<a id="xc-05"></a>
### XC-05 Errors

- <a id="xc-05-1"></a>**XC-05.1** Adapters raise `TransientError`, which is retried ([WF-01.2](ingestion.md#wf-01-2)), or `PermanentError(reason)`, which fails the file at once ([CMD-13](application.md#cmd-13)).
- <a id="xc-05-2"></a>**XC-05.2** Any other exception counts as transient until the attempt limit.

## Deployment and sizing

All figures in this section are estimates with low to medium confidence. The sample run replaces them ([SC-07](../success-criteria.md#sc-07)).

<a id="dep-01"></a>
### DEP-01 Ingestion VM

- <a id="dep-01-1"></a>**DEP-01.1** One 24 GB GPU (L4 or A10G class), 16 vCPU, 64 GB RAM, about 500 GB NVMe. Postgres runs on the same host. Compose profiles `ingest`, and `enrich` when used.

<a id="dep-02"></a>
### DEP-02 Serving VM

- <a id="dep-02-1"></a>**DEP-02.1** 4 to 8 vCPU, 32 GB RAM, no GPU. Runs postgres, tei on CPU and panel with profile `serve`.
- <a id="dep-02-2"></a>**DEP-02.2** Move after ingestion with `pg_dump -Fd` and restore of the `docstore` database, or by moving the data volume. The DBOS system database is not needed for serving.

<a id="dep-03"></a>
### DEP-03 Sizing for 50 GB

| Quantity | Estimate |
|---|---|
| Extracted text | 1 to 5 GB |
| Chunks at about 500 tokens | 1 to 5 million |
| Embeddings | About 2 KB per chunk as `halfvec`, so 2 to 10 GB; the HNSW index needs roughly as much memory again |
| Trigram index on chunk text | Unknown; possibly several times the text size ([RISK-06](../plan.md#risk-06)) |
| Time with little OCR | Extraction 1 to 3 h, embedding 3 to 6 h, HNSW build 0.5 to 2 h, enrichment 2 to 6 h; 6 to 12 h end to end |
| Heavy OCR | Adds 5 to 20 h or more |

<a id="dep-04"></a>
### DEP-04 Growth to 1 TB

- <a id="dep-04-1"></a>**DEP-04.1** Figures scale about 20 times. The design stays the same, but the HNSW memory need and the VM sizes of [DEP-01](#dep-01) and [DEP-02](#dep-02) must be revisited once the corpus passes about 200 GB.

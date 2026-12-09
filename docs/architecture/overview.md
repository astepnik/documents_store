# Architecture overview

## Principles

| ID | Principle |
|---|---|
| <a id="prn-01"></a>PRN-01 | One Postgres does everything: pgvector for vectors, `tsvector` for full text, `pg_trgm` for fuzzy match, btree and `jsonb` for metadata. No second search or vector store ([ADR-01](decisions.md#adr-01)). |
| <a id="prn-02"></a>PRN-02 | Postgres is also the job queue, through DBOS queues whose state lives in Postgres. No Redis, Celery or queue service ([ADR-02](decisions.md#adr-02)). |
| <a id="prn-03"></a>PRN-03 | Everything is resumable and idempotent. Re-running ingestion never duplicates data, and files are deduplicated by `sha256` ([WF-01.1](ingestion.md#wf-01-1), [ING-02](ingestion.md#ing-02)). |
| <a id="prn-04"></a>PRN-04 | No model or agent ever writes SQL. Agents only fill in arguments of fixed, parameterised functions ([QRY-01](application.md#qry-01), [MCP-01](application.md#mcp-01)). |
| <a id="prn-05"></a>PRN-05 | Read and write database roles are separate: queries use the read-only role, commands the write role ([ARCH-03](#arch-03), [XC-02](#xc-02)). |
| <a id="prn-06"></a>PRN-06 | Keep it lightweight: one compose file, a few small Python services, no frontend build step. |
| <a id="prn-07"></a>PRN-07 | Every annotation records its source and confidence ([META-01](data-model.md#meta-01)). |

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
    emb[Azure AI Foundry embeddings]
    src[Local path or SharePoint]
    ext[Word, PDF and e-mail extractors]
  end
  panel --> app
  mcp --> app
  wf --> app
  cli --> app
  app --> dom
  app -->|ports| rw
  app -->|ports| ro
  app -->|ports| emb
  app -->|ports| src
  app -->|ports| ext
```

The ports and adapters are listed in the tables below.

<a id="arch-02"></a>
### ARCH-02 Layers and dependency rule

- <a id="arch-02-1"></a>**ARCH-02.1** Domain: pure Python with no I/O. It holds the file status rules ([STS-01](data-model.md#sts-01)), the effective-value rule ([META-02](data-model.md#meta-02)), path and regex rule evaluation ([LAY-01](ingestion.md#lay-01), [LAY-02](ingestion.md#lay-02)) and chunk boundary logic ([ING-06](ingestion.md#ing-06)).
- <a id="arch-02-2"></a>**ARCH-02.2** Application: command and query handlers. They depend only on the domain and on ports.
- <a id="arch-02-3"></a>**ARCH-02.3** Ports: Python `Protocol` classes.
- <a id="arch-02-4"></a>**ARCH-02.4** Adapters: implement ports or drive handlers. Only adapters import I/O libraries.
- <a id="arch-02-5"></a>**ARCH-02.5** Imports point inward only. An `import-linter` contract in the test suite enforces this.

<a id="arch-03"></a>
### ARCH-03 Commands and queries

- <a id="arch-03-1"></a>**ARCH-03.1** A command changes state. It runs on the write role through [PORT-07](#port-07), in one transaction, and is idempotent.
- <a id="arch-03-2"></a>**ARCH-03.2** A query only reads. It runs on the read-only role through [PORT-08](#port-08) and may use SQL shaped for the read.
- <a id="arch-03-3"></a>**ARCH-03.3** This is not full CQRS: one database, no separate read store, no event sourcing and no replay.
- <a id="arch-03-4"></a>**ARCH-03.4** Inbound adapters call handlers only, never repositories or SQL directly.

## Services

All services run on one VM ([DEP-01](#dep-01)) from one compose file. All except postgres use the same `docstore` image with different entrypoints.

| ID | Service | Runs | Role |
|---|---|---|---|
| <a id="svc-01"></a>SVC-01 | `postgres` | `pgvector/pgvector:pg17` | App database `docstore` and DBOS system database `docstore_dbos` |
| <a id="svc-02"></a>SVC-02 | `tei` | **Retired**: embeddings come from Azure AI Foundry ([ADP-20](#adp-20)). | |
| <a id="svc-03"></a>SVC-03 | `panel` | `docstore panel` | Web panel, HTTP API, MCP at `/mcp`, DBOS client for enqueueing |
| <a id="svc-04"></a>SVC-04 | `extract-worker` | `docstore worker --queues scan,extract` | Scan, SharePoint download, extraction, chunking, rule-based metadata |
| <a id="svc-05"></a>SVC-05 | `embed-worker` | `docstore worker --queues embed` | Embeddings through Azure AI Foundry |
| <a id="svc-06"></a>SVC-06 | `enrich-worker` | **Retired**: no LLM for now ([SCOPE-04.4](../README.md#scope-04-4)). | |
| <a id="svc-07"></a>SVC-07 | `migrate` | `docstore migrate` | One-shot: applies schema and grants, then exits |
| <a id="svc-08"></a>SVC-08 | `llm` | **Retired**: no LLM for now ([SCOPE-04.4](../README.md#scope-04-4)). | |

## Ports

| ID | Port | Methods (sketch) | Adapters |
|---|---|---|---|
| <a id="port-01"></a>PORT-01 | `SourceStore` | `walk(source) -> Iterator[FileStat]`, `fetch(file) -> Path` (a local readable copy) | [ADP-01](#adp-01), [ADP-19](#adp-19) |
| <a id="port-02"></a>PORT-02 | `TextExtractor` | `extract(path, kind) -> Extracted` (text blocks with page numbers for PDFs, title, header fields) | [ADP-03](#adp-03), [ADP-04](#adp-04), [ADP-05](#adp-05) |
| <a id="port-03"></a>PORT-03 | `OcrEngine` | **Retired**: OCR is out of scope ([SCOPE-03.7](../README.md#scope-03-7)). | |
| <a id="port-04"></a>PORT-04 | `Tokenizer` | `offsets(text) -> list[tuple[int, int]]` | [ADP-21](#adp-21) |
| <a id="port-05"></a>PORT-05 | `Embedder` | `embed(texts) -> list[list[float]]` | [ADP-20](#adp-20) |
| <a id="port-06"></a>PORT-06 | `LlmClient` | **Retired**: no LLM for now ([SCOPE-04.4](../README.md#scope-04-4)). | |
| <a id="port-07"></a>PORT-07 | `WriteStore` | Unit of work on the write role, with one repository per table | [ADP-12](#adp-12) |
| <a id="port-08"></a>PORT-08 | `ReadStore` | Read-only query methods | [ADP-13](#adp-13) |
| <a id="port-09"></a>PORT-09 | `WorkQueue` | `enqueue(workflow, args, workflow_id, queue)` | [ADP-14](#adp-14) |

## Adapters

| ID | Adapter | Implementation |
|---|---|---|
| <a id="adp-01"></a>ADP-01 | `LocalSource` | `os.scandir`, recursive; path relative to the source root; `fetch` returns the file itself. |
| <a id="adp-02"></a>ADP-02 | `S3Source` | **Retired**: sources are local paths and SharePoint ([SCOPE-02.2](../README.md#scope-02-2)). |
| <a id="adp-03"></a>ADP-03 | `PdfTextExtractor` | `pdftotext -layout` from poppler, page by page, with a 120 s timeout per file; title and dates from PDF metadata. Reinstated when PDFs came back into scope ([OQ-08](../plan.md#oq-08)). |
| <a id="adp-04"></a>ADP-04 | `DocxExtractor` | `python-docx` paragraphs and tables; title, author and dates from core properties. |
| <a id="adp-05"></a>ADP-05 | `EmailExtractor` | Standard-library `email` for `.eml`, `extract-msg` for `.msg`: headers, text body (HTML stripped when no text part), attachment names. |
| <a id="adp-06"></a>ADP-06 | `PlainTextExtractor` | **Retired**: plain text is not in scope ([SCOPE-02.1](../README.md#scope-02-1)). |
| <a id="adp-07"></a>ADP-07 | `DoclingExtractor` | **Retired**: plain text extraction is enough for the PoC ([ADP-03](#adp-03)); layout work is out of scope ([SCOPE-03.1](../README.md#scope-03-1)). |
| <a id="adp-08"></a>ADP-08 | `TesseractOcr` | **Retired**: OCR is out of scope ([SCOPE-03.7](../README.md#scope-03-7)). |
| <a id="adp-09"></a>ADP-09 | `Bge3Tokenizer` | **Retired**: replaced by [ADP-21](#adp-21). |
| <a id="adp-10"></a>ADP-10 | `TeiEmbedder` | **Retired**: replaced by [ADP-20](#adp-20). |
| <a id="adp-11"></a>ADP-11 | `OpenAICompatLlm` | **Retired**: no LLM for now ([SCOPE-04.4](../README.md#scope-04-4)). |
| <a id="adp-12"></a>ADP-12 | `PgWriteStore` | `psycopg` 3 pool as `docstore_rw`; parameterised SQL only. |
| <a id="adp-13"></a>ADP-13 | `PgReadStore` | `psycopg` 3 pool as `docstore_ro`. |
| <a id="adp-14"></a>ADP-14 | `DbosWorkQueue` | DBOS client enqueue with deterministic workflow IDs ([WF-01.1](ingestion.md#wf-01-1)). |
| <a id="adp-15"></a>ADP-15 | Panel | FastAPI routes, Jinja templates and HTMX partials ([ADR-09](decisions.md#adr-09)). |
| <a id="adp-16"></a>ADP-16 | MCP | Official `mcp` Python SDK, FastMCP, mounted in the panel ([MCP-01](application.md#mcp-01)). |
| <a id="adp-17"></a>ADP-17 | Workflows | DBOS workflow and step functions that call command handlers ([WF-01](ingestion.md#wf-01)). |
| <a id="adp-18"></a>ADP-18 | CLI | Typer commands: `migrate`, `source add`, `source list`, `scan`, `status`, `build-index`, `report`, `worker`, `panel`, `hash-password`. |
| <a id="adp-19"></a>ADP-19 | `SharePointSource` | Microsoft Graph REST through `httpx`, with tokens from `azure-identity`. Delta listing and content download as in [ING-13](ingestion.md#ing-13). On 429 or 503 it waits for `Retry-After` and tries again, for up to 10 minutes, before raising a transient error. |
| <a id="adp-20"></a>ADP-20 | `AzureFoundryEmbedder` | `openai` SDK `AzureOpenAI` client against the deployment `EMBED_DEPLOYMENT`, with `dimensions = EMBED_DIMENSIONS` and `AZURE_OPENAI_API_VERSION`. Token from the managed identity, or an API key ([XC-06](#xc-06)). Paces calls to `EMBED_TPM_LIMIT` ([WF-01.6](ingestion.md#wf-01-6)). Handles 429 like [ADP-19](#adp-19). |
| <a id="adp-21"></a>ADP-21 | `TiktokenTokenizer` | `tiktoken` with the encoding of the embedding model (`cl100k_base` for `text-embedding-3-*`). |

## Modules

<a id="mod-01"></a>
### MOD-01 Layout

```text
docstore/
  domain/          model.py  kinds.py  status.py  metadata.py  rules.py  chunking.py
  application/     commands.py  queries.py
  ports/           protocols.py  errors.py
  adapters/
    wiring.py      composition root: builds adapters from settings
    outbound/      local_source.py  extractors.py  tokenizer.py  embeddings.py  pg_write.py  pg_read.py  queue.py
    inbound/       panel/ (app.py, templates/, static/htmx.min.js)  mcp.py  workflows.py  cli.py
  config.py
schema/            001_init.sql  002_roles.sql
rules/             path_rules.yaml  regex_rules.yaml
deploy/            initdb.sh  (roles and databases, run once by the postgres image)
tests/
compose.yaml  Dockerfile  .env.example
```

- <a id="mod-01-1"></a>**MOD-01.1** `sharepoint.py` arrives with [STEP-11](../plan.md#step-11).

<a id="mod-02"></a>
### MOD-02 Tests

- <a id="mod-02-1"></a>**MOD-02.1** Domain unit tests; port contract tests with in-memory fakes, including a fake embedder so tests make no Azure calls.
- <a id="mod-02-2"></a>**MOD-02.2** Integration tests against the compose Postgres, including the read-only role test of [SC-08.2](../success-criteria.md#sc-08-2).
- <a id="mod-02-3"></a>**MOD-02.3** A fixture corpus of at least 30 known Polish and English documents for [SC-05](../success-criteria.md#sc-05).
- <a id="mod-02-4"></a>**MOD-02.4** The `import-linter` contract of [ARCH-02.5](#arch-02-5).

<a id="mod-03"></a>
### MOD-03 Dependencies

- <a id="mod-03-1"></a>**MOD-03.1** Python 3.12, managed with `uv`, versions pinned in the lock file: `fastapi`, `jinja2`, `psycopg[pool]`, `dbos`, `mcp`, `httpx`, `openai`, `azure-identity`, `python-docx`, `extract-msg`, `tiktoken`, `typer`, `pyyaml`, `structlog`. HTMX is a vendored static file.
- <a id="mod-03-2"></a>**MOD-03.2** The worker image adds `poppler-utils` for `pdftotext` ([ADP-03](#adp-03)). No other system packages beyond the Python base image.

<a id="mod-04"></a>
### MOD-04 Code quality

- <a id="mod-04-1"></a>**MOD-04.1** `ruff format` and `ruff check` with the rule sets `E`, `W`, `F`, `I`, `B`, `UP`, `SIM`, `RUF`, `S`, `PL`, `PT`, `N`, `C4`, `PIE`, `RET` and `TID` ([ADR-17](decisions.md#adr-17)).
- <a id="mod-04-2"></a>**MOD-04.2** `mypy --strict` on the `docstore` package and the tests.
- <a id="mod-04-3"></a>**MOD-04.3** `lint-imports` with two contracts: layers point inward ([ARCH-02.5](#arch-02-5)), and domain, application and ports import no I/O library.
- <a id="mod-04-4"></a>**MOD-04.4** `pytest`: unit tests without a database, and integration tests that run when `DOCSTORE_TEST_DB` points at a Postgres with the roles of [XC-02](#xc-02) ([MOD-02.2](#mod-02-2)).
- <a id="mod-04-5"></a>**MOD-04.5** All four checks pass before every commit.
- <a id="mod-04-6"></a>**MOD-04.6** Before a release: `codespell`, `yamllint`, `shellcheck` on `deploy/`, `hadolint` on the Dockerfile, and `pip-audit` on the locked dependencies. `bandit`'s SQL warnings are known false positives: SQL text is assembled only from fixed column lists, and every value is a parameter.

## Cross-cutting

<a id="xc-01"></a>
### XC-01 Authentication

- <a id="xc-01-1"></a>**XC-01.1** Panel: HTTP basic auth on every route, with `PANEL_USER` and a bcrypt `PANEL_PASSWORD_HASH`. Placing the panel behind a VPN or an authenticating reverse proxy is also acceptable. It is never exposed publicly without authentication.
- <a id="xc-01-2"></a>**XC-01.2** MCP: bearer tokens from `MCP_TOKENS`, compared in constant time. Basic auth does not apply to `/mcp`.
- <a id="xc-01-3"></a>**XC-01.3** TLS ends at a reverse proxy on the VM. Compose services listen only on the private network or localhost.

<a id="xc-02"></a>
### XC-02 Database roles

- <a id="xc-02-1"></a>**XC-02.1** `docstore_owner` owns the schema, runs migrations ([SVC-07](#svc-07)) and builds the vector index ([CMD-07](application.md#cmd-07)).
- <a id="xc-02-2"></a>**XC-02.2** `docstore_rw` is used by workers and by command handlers. It also owns the DBOS system database.
- <a id="xc-02-3"></a>**XC-02.3** `docstore_ro` is used by every query and by the MCP server.
- <a id="xc-02-4"></a>**XC-02.4** The panel keeps two connection pools. A command handler gets only the write pool; a query handler gets only the read-only pool. Grants are in [TBL-08](data-model.md#tbl-08).

<a id="xc-03"></a>
### XC-03 Configuration

- <a id="xc-03-1"></a>**XC-03.1** Environment variables from one `.env` file. Values below are starting defaults.

  | Key | Default | Used by |
  |---|---|---|
  | `DATABASE_URL_OWNER`, `DATABASE_URL_RW`, `DATABASE_URL_RO`, `DBOS_SYSTEM_DATABASE_URL` | none | [XC-02](#xc-02), [ADP-12](#adp-12), [ADP-13](#adp-13), [ADP-17](#adp-17) |
  | `EMBED_PROVIDER` | `azure` (`fake` only in tests) | [ADP-20](#adp-20), [MOD-02.1](#mod-02-1) |
  | `AZURE_AUTH` | `managed_identity` (or `api_key`) | [XC-06](#xc-06) |
  | `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY` | none; the key only in `api_key` mode | [ADP-20](#adp-20) |
  | `EMBED_DEPLOYMENT`, `EMBED_DIMENSIONS`, `EMBED_BATCH`, `EMBED_TPM_LIMIT` | `text-embedding-3-large`, `1024`, `64`, none ([OQ-14](../plan.md#oq-14)) | [ADP-20](#adp-20), [WF-01.6](ingestion.md#wf-01-6) |
  | `AZURE_OPENAI_API_VERSION`, `EMBED_USD_PER_MILLION_TOKENS` | `2024-10-21`, `0.13` | [ADP-20](#adp-20), [ING-10.3](ingestion.md#ing-10-3) |
  | `EXECUTOR_ID` | per worker service | [WF-01.3](ingestion.md#wf-01-3) |
  | `CHUNK_TOKENS`, `CHUNK_OVERLAP` | `500`, `50` | [ING-06](ingestion.md#ing-06) |
  | `PDF_MIN_CHARS_PER_PAGE` | `50` | [ING-04.3](ingestion.md#ing-04-3) |
  | `MAX_ATTEMPTS` | `3` | [WF-01.2](ingestion.md#wf-01-2) |
  | `QUEUE_CONCURRENCY_*` | see [WF-01](ingestion.md#wf-01) | [WF-01](ingestion.md#wf-01) |
  | `SEARCH_POOL`, `RRF_K`, `CLIENT_SIMILARITY` | `100`, `60`, `0.4` | [QRY-01](application.md#qry-01) |
  | `PANEL_USER`, `PANEL_PASSWORD_HASH`, `MCP_TOKENS` | none | [XC-01](#xc-01) |

- <a id="xc-03-2"></a>**XC-03.2** SharePoint settings are per source, in `sources.settings` ([TBL-01](data-model.md#tbl-01)).

<a id="xc-04"></a>
### XC-04 Logging and progress

- <a id="xc-04-1"></a>**XC-04.1** `structlog` JSON logs carry `file_id`, `doc_id`, `workflow_id` and `stage`.
- <a id="xc-04-2"></a>**XC-04.2** The panel reads progress from the database ([QRY-04](application.md#qry-04)), never from logs.

<a id="xc-05"></a>
### XC-05 Errors

- <a id="xc-05-1"></a>**XC-05.1** Adapters raise `TransientError`, which is retried ([WF-01.2](ingestion.md#wf-01-2)), or `PermanentError(reason)`, which fails the file at once ([CMD-13](application.md#cmd-13)).
- <a id="xc-05-2"></a>**XC-05.2** Any other exception counts as transient until the attempt limit.

<a id="xc-06"></a>
### XC-06 Azure identity

- <a id="xc-06-1"></a>**XC-06.1** The VM has a system-assigned managed identity. `azure-identity` `DefaultAzureCredential` uses it on the VM and the developer's Azure CLI login elsewhere.
- <a id="xc-06-2"></a>**XC-06.2** The identity has an inference role on the Azure AI Foundry resource, such as Cognitive Services OpenAI User.
- <a id="xc-06-3"></a>**XC-06.3** For SharePoint, a tenant admin grants the identity the Microsoft Graph application permission `Sites.Selected`, then read access to each listed site ([OQ-11](../plan.md#oq-11)).
- <a id="xc-06-4"></a>**XC-06.4** In this mode no Azure or Graph secret is stored on the VM. The `api_key` mode is for local development only.

## Deployment and sizing

All figures in this section are estimates with low to medium confidence. The sample run replaces them ([SC-07](../success-criteria.md#sc-07)).

<a id="dep-01"></a>
### DEP-01 Azure VM

- <a id="dep-01-1"></a>**DEP-01.1** One Linux VM without a GPU runs every service: 8 to 16 vCPU, 64 GB RAM, 512 GB to 1 TB of premium SSD, in Poland Central or Germany West Central ([OQ-04](../plan.md#oq-04)). The size is open.
- <a id="dep-01-2"></a>**DEP-01.2** It sits in the same region as the Azure AI Foundry resource, to keep the query-embedding call short ([SC-10.3](../success-criteria.md#sc-10-3)).
- <a id="dep-01-3"></a>**DEP-01.3** Backups: a daily `pg_dump` of `docstore` plus VM disk snapshots. The DBOS system database does not need backup once ingestion has finished.

<a id="dep-02"></a>
### DEP-02 Serving VM

**Retired**: one VM does both ingestion and serving ([ADR-15](decisions.md#adr-15)).

<a id="dep-03"></a>
### DEP-03 Sizing for 50 GB

| Quantity | Estimate |
|---|---|
| Extracted text | 1 to 5 GB |
| Chunks at about 500 tokens | 1 to 5 million, so about 0.5 to 2.5 billion tokens to embed |
| Embeddings | About 2 KB per chunk as `halfvec(1024)`, so 2 to 10 GB; the HNSW index needs roughly as much memory again |
| Trigram index on chunk text | Unknown; possibly several times the text size ([RISK-06](../plan.md#risk-06)) |
| Extraction time | 1 to 3 h; SharePoint download time depends on Graph throttling |
| Embedding time | Set by the deployment's quota: 55 to 280 h (2 to 12 days) at 150,000 tokens per minute, 8 to 42 h at 1 million, 2 to 8 h at 5 million ([RISK-09](../plan.md#risk-09), [OQ-14](../plan.md#oq-14)) |
| Embedding cost | About USD 65 to 325 per full pass at the `text-embedding-3-large` list price of about USD 0.13 per million tokens; check the regional Azure price |
| HNSW build | 0.5 to 2 h |

<a id="dep-04"></a>
### DEP-04 Growth to 1 TB

- <a id="dep-04-1"></a>**DEP-04.1** Figures scale about 20 times. The design stays the same, but the VM's memory for HNSW and the embedding quota must be revisited once the corpus passes about 200 GB.

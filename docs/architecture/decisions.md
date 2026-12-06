# Decisions

Short architecture decision records. Each has context, decision, consequences and alternatives.

<a id="adr-01"></a>
### ADR-01 Postgres is the only store and search engine

- <a id="adr-01-1"></a>**ADR-01.1** Context: the handoff requires one database for vectors, full text, fuzzy match and metadata ([PRN-01](overview.md#prn-01)).
- <a id="adr-01-2"></a>**ADR-01.2** Decision: pgvector with `halfvec(1024)`, `tsvector` with the `simple` configuration, `pg_trgm`, btree and `jsonb`, all in the `docstore` database ([TBL-05](data-model.md#tbl-05)).
- <a id="adr-01-3"></a>**ADR-01.3** Consequences: one backup and one permission model. The `simple` configuration does no stemming, so Polish inflections match only through vector or fuzzy search.
- <a id="adr-01-4"></a>**ADR-01.4** Alternatives: Elasticsearch, Tantivy, LanceDB, a separate vector database. All are excluded by the handoff.

<a id="adr-02"></a>
### ADR-02 DBOS for durable workflows and queues

- <a id="adr-02-1"></a>**ADR-02.1** Context: the handoff asks for a Postgres-backed queue with `FOR UPDATE SKIP LOCKED`, requeueing of stuck rows and an attempt limit. The user chose to keep DBOS ([SCOPE-04.1](../README.md#scope-04-1)).
- <a id="adr-02-2"></a>**ADR-02.2** Decision: DBOS Transact workflows and queues ([WF-01](ingestion.md#wf-01)), with state in a DBOS system database on the same Postgres ([TBL-07](data-model.md#tbl-07)). This replaces the handoff's claim SQL and requeue sweeper. The `files` table remains the status the panel shows.
- <a id="adr-02-3"></a>**ADR-02.3** Consequences: crash recovery, retries and per-queue concurrency come from the library. Workers need stable executor IDs, and per-service queue selection must be verified ([RISK-08](../plan.md#risk-08)). There is still no Redis, Celery or queue service.
- <a id="adr-02-4"></a>**ADR-02.4** Alternatives: the handoff's hand-written claim loop, which is less code to depend on but needs its own recovery and retry logic.

<a id="adr-03"></a>
### ADR-03 MCP server in v1, read-only, mounted in the panel

- <a id="adr-03-1"></a>**ADR-03.1** Context: the handoff lists MCP as a non-goal. The user chose to keep it ([SCOPE-04.2](../README.md#scope-04-2)).
- <a id="adr-03-2"></a>**ADR-03.2** Decision: three read-only tools over the same query functions as the panel, mounted at `/mcp` in the panel app, with bearer tokens ([MCP-01](application.md#mcp-01)).
- <a id="adr-03-3"></a>**ADR-03.3** Consequences: no extra service, and panel and MCP results cannot drift apart ([SC-09](../success-criteria.md#sc-09)). The later chat tab uses the same functions.
- <a id="adr-03-4"></a>**ADR-03.4** Alternatives: a separate MCP service, which adds a container for no gain at this scale.

<a id="adr-04"></a>
### ADR-04 Light hexagonal architecture with commands and queries

- <a id="adr-04-1"></a>**ADR-04.1** Context: the user asked for hexagonal architecture with separate commands and queries but not full CQRS ([SCOPE-04.3](../README.md#scope-04-3)). The handoff separates read and write database roles.
- <a id="adr-04-2"></a>**ADR-04.2** Decision: one package with domain, application, ports and adapters ([ARCH-02](overview.md#arch-02)). Commands use the write role and queries the read-only role ([ARCH-03](overview.md#arch-03)).
- <a id="adr-04-3"></a>**ADR-04.3** Consequences: the role split is enforced by construction, and adapters such as the embedder, LLM or source can be swapped by configuration.
- <a id="adr-04-4"></a>**ADR-04.4** Alternatives: plain scripts per service, which are simpler at first but mix SQL, I/O and rules.

<a id="adr-05"></a>
### ADR-05 TEI serving bge-m3

- <a id="adr-05-1"></a>**ADR-05.1** Context: Polish and English text, a 24 GB GPU for ingestion and a CPU-only serving VM.
- <a id="adr-05-2"></a>**ADR-05.2** Decision: Hugging Face Text Embeddings Inference with `BAAI/bge-m3`, 1024 dimensions, stored as `halfvec` ([SVC-02](overview.md#svc-02)). The GPU image is used for ingestion and the CPU image for query embedding.
- <a id="adr-05-3"></a>**ADR-05.3** Consequences: multilingual embeddings with an 8,192-token input limit; changing the model means re-embedding every chunk.
- <a id="adr-05-4"></a>**ADR-05.4** Alternatives: Ollama, which is much slower for bulk embedding; embedding APIs, which send text off the VM.

<a id="adr-06"></a>
### ADR-06 Extraction without a Tika server

- <a id="adr-06-1"></a>**ADR-06.1** Context: the handoff allows Apache Tika or `pdftotext`. The PoC types are PDF, DOCX, plain text, `.eml` and `.msg`.
- <a id="adr-06-2"></a>**ADR-06.2** Decision: `pdftotext`, `python-docx`, the standard-library `email` module, `extract-msg` and `charset-normalizer` inside the worker image ([ADP-03](overview.md#adp-03) to [ADP-06](overview.md#adp-06)). Docling stays optional for layout-heavy PDFs ([ADP-07](overview.md#adp-07)).
- <a id="adr-06-3"></a>**ADR-06.3** Consequences: no Java service to run. Other formats need a new extractor, or Tika later.
- <a id="adr-06-4"></a>**ADR-06.4** Alternatives: a Tika server container, which covers more formats at the cost of one more service.

<a id="adr-07"></a>
### ADR-07 Chunking

- <a id="adr-07-1"></a>**ADR-07.1** Decision: about 500 tokens with 50 tokens of overlap, counted with the bge-m3 tokenizer and split at paragraph and sentence boundaries ([ING-06](ingestion.md#ing-06)).
- <a id="adr-07-2"></a>**ADR-07.2** Consequences: 1 to 5 million chunks for 50 GB ([DEP-03](overview.md#dep-03)). Changing chunk size means re-chunking and re-embedding.

<a id="adr-08"></a>
### ADR-08 Hybrid ranking by reciprocal rank fusion

- <a id="adr-08-1"></a>**ADR-08.1** Context: full-text and vector scores are not comparable.
- <a id="adr-08-2"></a>**ADR-08.2** Decision: filters first, then RRF over document ranks from the two lists, with k = 60 and pools of 100 chunks ([QRY-01](application.md#qry-01)). pgvector iterative scans keep filtered vector results complete.
- <a id="adr-08-3"></a>**ADR-08.3** Consequences: no score calibration and no reranker, as the handoff asks.
- <a id="adr-08-4"></a>**ADR-08.4** Alternatives: weighted score blending, which needs tuning per corpus.

<a id="adr-09"></a>
### ADR-09 Panel with FastAPI, Jinja and HTMX

- <a id="adr-09-1"></a>**ADR-09.1** Decision: server-rendered pages with HTMX partials and a vendored HTMX file; no JavaScript build ([ADP-15](overview.md#adp-15)).
- <a id="adr-09-2"></a>**ADR-09.2** Consequences: one container. The Ingestion tab refreshes by polling.

<a id="adr-10"></a>
### ADR-10 Authentication

- <a id="adr-10-1"></a>**ADR-10.1** Decision: basic auth on the panel, or a VPN or authenticating reverse proxy in front of it, and bearer tokens on MCP ([XC-01](overview.md#xc-01)).
- <a id="adr-10-2"></a>**ADR-10.2** Consequences: enough for one operator or a small team ([ASM-04](../README.md#asm-04)). There are no per-user permissions ([SCOPE-03.3](../README.md#scope-03-3)).

<a id="adr-11"></a>
### ADR-11 Separate ingestion and serving VMs

- <a id="adr-11-1"></a>**ADR-11.1** Decision: ingest on a GPU VM, then move the database to a CPU VM for serving ([DEP-01](overview.md#dep-01), [DEP-02](overview.md#dep-02)). Nothing is provider-specific ([ASM-05](../README.md#asm-05)).
- <a id="adr-11-2"></a>**ADR-11.2** Consequences: the GPU is paid for only during ingestion. A later incremental ingest needs the GPU VM again, or runs slowly on CPU.

<a id="adr-12"></a>
### ADR-12 Optional LLM enrichment on the first page

- <a id="adr-12-1"></a>**ADR-12.1** Decision: enrichment runs only on request (`--enrich`), after a file is `done`, on the first page only, through an OpenAI-compatible endpoint ([LLM-01](ingestion.md#llm-01)).
- <a id="adr-12-2"></a>**ADR-12.2** Consequences: search works without any LLM. LLM values never override manual or rule-based values ([META-02](data-model.md#meta-02)), and re-runs are selective by prompt version.

<a id="adr-13"></a>
### ADR-13 Plain SQL migrations

- <a id="adr-13-1"></a>**ADR-13.1** Decision: numbered SQL files in `schema/`, applied in order by a small runner that records them in [TBL-09](data-model.md#tbl-09) ([SVC-07](overview.md#svc-07)).
- <a id="adr-13-2"></a>**ADR-13.2** Consequences: no ORM or migration framework. Every change is a new file; applied files are never edited.

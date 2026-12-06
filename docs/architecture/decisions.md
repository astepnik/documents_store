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
- <a id="adr-04-3"></a>**ADR-04.3** Consequences: the role split is enforced by construction, and adapters such as the embedder or a source can be swapped by configuration.
- <a id="adr-04-4"></a>**ADR-04.4** Alternatives: plain scripts per service, which are simpler at first but mix SQL, I/O and rules.

<a id="adr-05"></a>
### ADR-05 TEI serving bge-m3

**Retired.** Embeddings come from Azure AI Foundry ([ADR-14](#adr-14)).

<a id="adr-06"></a>
### ADR-06 Extraction without a Tika server

- <a id="adr-06-1"></a>**ADR-06.1** Context: the handoff allows Apache Tika or `pdftotext`. The PoC types are Word `.docx`, PDF with a text layer, `.eml` and `.msg` ([SCOPE-02.1](../README.md#scope-02-1)).
- <a id="adr-06-2"></a>**ADR-06.2** Decision: `pdftotext`, `python-docx`, the standard-library `email` module and `extract-msg`, with `charset-normalizer` for e-mail bodies, inside the worker image ([ADP-03](overview.md#adp-03) to [ADP-05](overview.md#adp-05)).
- <a id="adr-06-3"></a>**ADR-06.3** Consequences: no Java service; one system package, `poppler-utils` ([MOD-03.2](overview.md#mod-03-2)). `.doc` and other formats are skipped until a new extractor is added ([OQ-09](../plan.md#oq-09)), and scanned PDFs are skipped because there is no OCR for now ([SCOPE-03.7](../README.md#scope-03-7)).
- <a id="adr-06-4"></a>**ADR-06.4** Alternatives: a Tika server container, which covers more formats at the cost of one more service.

<a id="adr-07"></a>
### ADR-07 Chunking

- <a id="adr-07-1"></a>**ADR-07.1** Decision: about 500 tokens with 50 tokens of overlap, counted with `tiktoken` in the embedding model's encoding ([ADP-21](overview.md#adp-21)) and split at paragraph and sentence boundaries ([ING-06](ingestion.md#ing-06)).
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

**Retired.** Everything runs on one Azure VM without a GPU ([ADR-15](#adr-15)).

<a id="adr-12"></a>
### ADR-12 Optional LLM enrichment on the first page

**Retired.** No LLM for now ([SCOPE-04.4](../README.md#scope-04-4)). Metadata comes from files, paths and regular expressions only ([META-01.2](data-model.md#meta-01-2)).

<a id="adr-13"></a>
### ADR-13 Plain SQL migrations

- <a id="adr-13-1"></a>**ADR-13.1** Decision: numbered SQL files in `schema/`, applied in order by a small runner that records them in [TBL-09](data-model.md#tbl-09) ([SVC-07](overview.md#svc-07)).
- <a id="adr-13-2"></a>**ADR-13.2** Consequences: no ORM or migration framework. Every change is a new file; applied files are never edited.

<a id="adr-14"></a>
### ADR-14 Azure AI Foundry for embeddings

- <a id="adr-14-1"></a>**ADR-14.1** Context: the user chose Azure AI Foundry for embeddings and no local model ([SCOPE-04.5](../README.md#scope-04-5)). Text is Polish and English.
- <a id="adr-14-2"></a>**ADR-14.2** Decision: an Azure OpenAI embedding deployment in Foundry, by default `text-embedding-3-large` called with `dimensions = 1024` and stored as `halfvec(1024)` ([TBL-05](data-model.md#tbl-05)). It is a regional Standard deployment in the VM's region, called through the `openai` package's `AzureOpenAI` client with a managed identity ([ADP-20](overview.md#adp-20), [XC-06](overview.md#xc-06)). The model is confirmed in [OQ-10](../plan.md#oq-10).
- <a id="adr-14-3"></a>**ADR-14.3** Consequences: document text leaves the VM for the Foundry region ([RISK-10](../plan.md#risk-10)); throughput is bounded by the deployment's tokens-per-minute quota ([WF-01.6](ingestion.md#wf-01-6), [RISK-09](../plan.md#risk-09)); each embedding pass has a cost ([DEP-03](overview.md#dep-03)). Changing the model or width means re-embedding every chunk.
- <a id="adr-14-4"></a>**ADR-14.4** Alternatives: Cohere Embed v4 from the Foundry catalogue, multilingual with a similar price, behind the same port; local TEI with bge-m3, which needs a GPU ([ADR-05](#adr-05)).

<a id="adr-15"></a>
### ADR-15 One Azure VM without a GPU

- <a id="adr-15-1"></a>**ADR-15.1** Context: no local model remains, so nothing needs a GPU ([SCOPE-04.6](../README.md#scope-04-6)).
- <a id="adr-15-2"></a>**ADR-15.2** Decision: Postgres, the workers, the panel and MCP run in Docker Compose on one Azure VM in the Foundry region ([DEP-01](overview.md#dep-01)).
- <a id="adr-15-3"></a>**ADR-15.3** Consequences: one machine to back up and secure; ingestion and serving share it, so a full re-ingest competes with search for CPU. The VM can be resized for the bulk load and shrunk afterwards.
- <a id="adr-15-4"></a>**ADR-15.4** Alternatives: Azure Database for PostgreSQL with pgvector, which removes database operations but adds a second service to configure ([DEP-04](overview.md#dep-04)).

<a id="adr-16"></a>
### ADR-16 SharePoint through Microsoft Graph

- <a id="adr-16-1"></a>**ADR-16.1** Context: SharePoint document libraries are a source ([SCOPE-02.1](../README.md#scope-02-1)).
- <a id="adr-16-2"></a>**ADR-16.2** Decision: Graph `driveItem` delta queries and content downloads, authenticated by the VM's managed identity with the `Sites.Selected` application permission granted per site ([ADP-19](overview.md#adp-19), [ING-13](ingestion.md#ing-13), [OQ-11](../plan.md#oq-11)).
- <a id="adr-16-3"></a>**ADR-16.3** Consequences: incremental scans list only changes; SharePoint columns become metadata. A tenant administrator has to grant each site, and Graph throttling slows large first scans ([RISK-11](../plan.md#risk-11)).
- <a id="adr-16-4"></a>**ADR-16.4** Alternatives: syncing or exporting libraries to a folder and scanning it as a local source, which needs no grant but loses columns and incremental listing.

<a id="adr-17"></a>
### ADR-17 Language, code architecture and tooling

- <a id="adr-17-1"></a>**ADR-17.1** Context: the user asked which language, code architecture and linters the first version uses.
- <a id="adr-17-2"></a>**ADR-17.2** Decision: Python 3.12 managed with `uv`, in the light hexagonal layout of [ARCH-02](overview.md#arch-02) with commands and queries ([ARCH-03](overview.md#arch-03)). Checks: `ruff` for formatting and linting, `mypy --strict`, `import-linter` for the layer rule, and `pytest` against a real Postgres ([MOD-04](overview.md#mod-04)).
- <a id="adr-17-3"></a>**ADR-17.3** Consequences: the libraries the design depends on are first-class in Python: DBOS, the `mcp` SDK, the Azure and OpenAI SDKs, `python-docx`, `extract-msg` and `tiktoken`. Strict typing and the import contracts keep the layers honest without a heavier framework.
- <a id="adr-17-4"></a>**ADR-17.4** Alternatives: TypeScript, which has DBOS and MCP SDKs but weaker document-extraction libraries; C# or Java, which fit Azure well but add more code for the same PoC.

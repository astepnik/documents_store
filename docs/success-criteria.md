# Success criteria

The PoC is accepted when every check marked **(gate)** passes. The other checks are measured and reported. Unless a check says otherwise, it runs on the sample of [SC-01.1](#sc-01-1).

<a id="sc-01"></a>
### SC-01 Sample ingestion completes

- <a id="sc-01-1"></a>**SC-01.1** **(gate)** A sample of at least 2 GB is ingested in sample mode ([ING-10](architecture/ingestion.md#ing-10)). It contains every file type of [SCOPE-02.1](README.md#scope-02-1), from a local path and from at least one SharePoint library.
- <a id="sc-01-2"></a>**SC-01.2** **(gate)** After the run, every sampled file is `done`, `skipped` or `failed`; none is left in an in-progress status ([STS-01](architecture/data-model.md#sts-01)). Method: SQL count by status.
- <a id="sc-01-3"></a>**SC-01.3** Every `done` file has one document with at least one chunk, and every chunk has an embedding. Method: SQL.

<a id="sc-02"></a>
### SC-02 Failures are visible and retryable

- <a id="sc-02-1"></a>**SC-02.1** **(gate)** Every failed file is listed in the Ingestion tab with its path, stage, error and attempt count ([F-07](features.md#f-07)).
- <a id="sc-02-2"></a>**SC-02.2** **(gate)** After the cause is removed, for example a corrupt file replaced, Retry in the panel takes the file to `done` with no other manual step ([CMD-04](architecture/application.md#cmd-04)).
- <a id="sc-02-3"></a>**SC-02.3** A failing step is retried automatically up to the configured attempt limit before the file is marked `failed` ([ING-12](architecture/ingestion.md#ing-12)).
- <a id="sc-02-4"></a>**SC-02.4** Throttling by Azure AI Foundry or Microsoft Graph never fails a file: the run slows down and completes ([WF-01.6](architecture/ingestion.md#wf-01-6)).

<a id="sc-03"></a>
### SC-03 Resumable and idempotent

- <a id="sc-03-1"></a>**SC-03.1** **(gate)** Killing all workers mid-run and starting them again completes the run with no manual step. Document and chunk counts equal those of an uninterrupted run over the same sample.
- <a id="sc-03-2"></a>**SC-03.2** **(gate)** Scanning an unchanged source again creates 0 documents, 0 chunks and 0 embedding calls, and downloads nothing from SharePoint.
- <a id="sc-03-3"></a>**SC-03.3** A file copied to a second path is processed once; the copy is `skipped` as a duplicate by `sha256` ([ING-02.3](architecture/ingestion.md#ing-02-3)).
- <a id="sc-03-4"></a>**SC-03.4** Changing one file's content re-processes only that file and replaces its document and chunks.
- <a id="sc-03-5"></a>**SC-03.5** A SharePoint rescan lists only changes since the last scan and downloads only items whose content changed ([ING-13](architecture/ingestion.md#ing-13)).

<a id="sc-04"></a>
### SC-04 Acceptance query

- <a id="sc-04-1"></a>**SC-04.1** **(gate)** A query of the form "invoice, 2007, client X", entered as text `invoice`, client `X` and dates 2007-01-01 to 2007-12-31, returns the correct documents. Method: for three such queries chosen by the user, every document the user marks relevant is in the top 20, and every returned document matches the filters.
- <a id="sc-04-2"></a>**SC-04.2** **(gate)** The ranking combines metadata filters with full-text and vector ranks fused by RRF ([QRY-01.5](architecture/application.md#qry-01-5)). Each hit shows its full-text and vector rank.

<a id="sc-05"></a>
### SC-05 Each search mode works

Measured on a fixture of at least 30 known documents in Polish and English ([MOD-02](architecture/overview.md#mod-02)).

- <a id="sc-05-1"></a>**SC-05.1** Full text: an exact word or number from a document finds it at rank 1.
- <a id="sc-05-2"></a>**SC-05.2** Fuzzy: a client or file name with one or two typos, or with Polish diacritics dropped, finds the document in the top 5.
- <a id="sc-05-3"></a>**SC-05.3** Vector: a paraphrase finds the document in the top 10, including a Polish query for an English document and the reverse.
- <a id="sc-05-4"></a>**SC-05.4** Filters only: filters without text return exactly the matching documents, newest first.
- <a id="sc-05-5"></a>**SC-05.5** Path prefix: results are limited to files under the prefix.

<a id="sc-06"></a>
### SC-06 Retrieval quality baseline

- <a id="sc-06-1"></a>**SC-06.1** The user writes at least 20 real test queries with their expected documents before [STEP-09](plan.md#step-09).
- <a id="sc-06-2"></a>**SC-06.2** Recall@10 and MRR are reported for hybrid, full-text-only and vector-only modes. If hybrid recall@10 is below the better single mode, the report lists the queries where it loses.

<a id="sc-07"></a>
### SC-07 Throughput measured before the full run

- <a id="sc-07-1"></a>**SC-07.1** **(gate)** The sample-run report gives files and MB per hour for extraction, the SharePoint download rate, chunks and tokens per minute for embedding against the deployment's quota, and skipped files by type, with PDFs without a text layer counted separately ([ING-10.3](architecture/ingestion.md#ing-10-3)).
- <a id="sc-07-2"></a>**SC-07.2** **(gate)** The report extrapolates time, disk and embedding cost for 50 GB and is shown to the user before [STEP-09](plan.md#step-09) starts ([RULE-05](README.md#rule-05)).

<a id="sc-08"></a>
### SC-08 Access separation

- <a id="sc-08-1"></a>**SC-08.1** **(gate)** Every panel route and the MCP endpoint reject requests without valid credentials ([XC-01](architecture/overview.md#xc-01)).
- <a id="sc-08-2"></a>**SC-08.2** **(gate)** Search, read, list-path, the document view and the MCP tools run on the read-only role. A test proves that role cannot insert, update or delete ([XC-02](architecture/overview.md#xc-02)).
- <a id="sc-08-3"></a>**SC-08.3** Scan, retry, pause, resume and annotation edits run only through commands on the write role ([ARCH-03](architecture/overview.md#arch-03)).
- <a id="sc-08-4"></a>**SC-08.4** In managed-identity mode, no Azure or Graph secret is stored on the VM ([XC-06](architecture/overview.md#xc-06)).

<a id="sc-09"></a>
### SC-09 MCP tools match the panel

- <a id="sc-09-1"></a>**SC-09.1** **(gate)** For the same arguments, the MCP tools return the same documents in the same order as the panel ([MCP-02](architecture/application.md#mcp-02), [MCP-03](architecture/application.md#mcp-03), [MCP-04](architecture/application.md#mcp-04)).
- <a id="sc-09-2"></a>**SC-09.2** The MCP server lists no tool that changes data.
- <a id="sc-09-3"></a>**SC-09.3** A standard MCP client, such as MCP Inspector or Claude Desktop, connects with a bearer token and calls each tool.

<a id="sc-10"></a>
### SC-10 Full run and vector index

- <a id="sc-10-1"></a>**SC-10.1** The full corpus of about 50 GB is ingested, with at most 1% of files `failed`, each with a recorded error. The target is to be confirmed ([OQ-05](plan.md#oq-05)).
- <a id="sc-10-2"></a>**SC-10.2** The HNSW index is built after the bulk load, and its build time and peak memory are recorded ([ING-09](architecture/ingestion.md#ing-09)).
- <a id="sc-10-3"></a>**SC-10.3** p95 latency of hybrid search with filters is at most 2 s over 50 queries, including the Azure call that embeds the query. The target is to be confirmed ([OQ-05](plan.md#oq-05)).
- <a id="sc-10-4"></a>**SC-10.4** [SC-06](#sc-06) is re-run on the full corpus and reported.

<a id="sc-11"></a>
### SC-11 Enrichment is recorded and re-runnable

**Retired**: no LLM for now ([SCOPE-04.4](README.md#scope-04-4)).

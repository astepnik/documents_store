# Ingestion

Ingestion runs as DBOS workflows on Postgres-backed queues ([ADR-02](decisions.md#adr-02)). Each workflow step calls one command ([CMD-08](application.md#cmd-08) to [CMD-13](application.md#cmd-13)), and the per-file status the panel shows is owned by [STS-01](data-model.md#sts-01). There is no AI in the pipeline except the embedding call ([SCOPE-04.4](../README.md#scope-04-4)).

```mermaid
flowchart LR
  scan[Scan workflow] -->|new or changed file| ext[File workflow: extract]
  ext -->|text found| emb[Embed workflow]
  ext -->|duplicate, unsupported, no text or scanned PDF| skip((skipped))
  emb --> done((done))
```

## Workflows and queues

<a id="wf-01"></a>
### WF-01 Queues and durability

| Queue | Default concurrency | Service |
|---|---|---|
| `scan` | 1 | [SVC-04](overview.md#svc-04) |
| `extract` | vCPU count minus 2 | [SVC-04](overview.md#svc-04) |
| `embed` | 1 | [SVC-05](overview.md#svc-05) |

- <a id="wf-01-1"></a>**WF-01.1** Workflow IDs are deterministic: `scan:{scan_id}`, `file:{file_id}:{version}:{retry}` and `embed:{file_id}:{version}:{retry}`, where `version` is size and modification time for local files and the `etag` for SharePoint files in `file:` IDs, and the `sha256` in `embed:` IDs. Enqueueing an ID that already exists does nothing, which makes re-runs idempotent. `retry` starts at 0 and is raised only by [CMD-04](application.md#cmd-04).
- <a id="wf-01-2"></a>**WF-01.2** Each step is a DBOS step that DBOS retries up to `MAX_ATTEMPTS` times with exponential backoff, for transient errors only ([XC-05](overview.md#xc-05)). A permanent error, or the last failed attempt, runs [CMD-13](application.md#cmd-13).
- <a id="wf-01-3"></a>**WF-01.3** After a crash, DBOS resumes each pending workflow from its last completed step when its worker restarts. Each worker service runs with a stable executor ID so its own workflows are recovered.
- <a id="wf-01-4"></a>**WF-01.4** Before its main step, each workflow reads its stage's `paused` flag ([TBL-06](data-model.md#tbl-06)). While paused it sleeps durably for 10 s and checks again. Steps already running finish.
- <a id="wf-01-5"></a>**WF-01.5** Queue concurrency comes from `QUEUE_CONCURRENCY_<QUEUE>` ([XC-03](overview.md#xc-03)).
- <a id="wf-01-6"></a>**WF-01.6** [ADP-20](overview.md#adp-20) paces itself: before each call it waits until the tokens sent in the last minute plus this batch fit `EMBED_TPM_LIMIT`. A DBOS queue limiter was not used, because it limits workflow starts, not tokens. Pacing is per process, so one embed worker runs. A 429 response is still possible; the adapter waits for its `retry-after` header and retries for up to 10 minutes, then raises a transient error ([XC-05](overview.md#xc-05)).

<a id="wf-02"></a>
### WF-02 Scan workflow

- <a id="wf-02-1"></a>**WF-02.1** Queue `scan`, started by [CMD-02](application.md#cmd-02). It lists the source through [PORT-01](overview.md#port-01) in pages of 1,000 files: a folder walk for local sources ([ING-01](#ing-01)), a delta listing for SharePoint ([ING-13](#ing-13)).
- <a id="wf-02-2"></a>**WF-02.2** For each page it hashes new and changed local files, calls [CMD-08](application.md#cmd-08), and enqueues [WF-03](#wf-03) for each file returned.
- <a id="wf-02-3"></a>**WF-02.3** In sample mode it stops enqueueing once the queued bytes reach the budget ([ING-10](#ing-10)). It finishes by setting `finished_at` on the scan, and for SharePoint by saving the new delta link ([ING-13.1](#ing-13-1)).

<a id="wf-03"></a>
### WF-03 File workflow

- <a id="wf-03-1"></a>**WF-03.1** Queue `extract`. One step runs [CMD-09](application.md#cmd-09). Then `extracted` enqueues [WF-04](#wf-04), and `skipped` ends.

<a id="wf-04"></a>
### WF-04 Embed workflow

- <a id="wf-04-1"></a>**WF-04.1** Queue `embed`. It repeats [CMD-10](application.md#cmd-10), one step per batch, until the file is `done`.

<a id="wf-05"></a>
### WF-05 OCR workflow

**Retired.** No OCR; scanned PDFs are skipped ([SCOPE-03.7](../README.md#scope-03-7)).

<a id="wf-06"></a>
### WF-06 Enrich workflow

**Retired.** No LLM for now ([ADR-12](decisions.md#adr-12)).

## Pipeline steps

<a id="ing-01"></a>
### ING-01 Scan

- <a id="ing-01-1"></a>**ING-01.1** Walk a local source recursively and record path, size and modification time. Hidden and system files, such as names starting with `.` or `~$`, are ignored.
- <a id="ing-01-2"></a>**ING-01.2** The kind comes from the extension: `.docx`, `.pdf`, `.eml`, `.msg`. Any other file, including `.doc`, is recorded as `skipped` with reason `unsupported_type` ([OQ-09](../plan.md#oq-09)). The skipped counts by extension appear in the sample report ([ING-10.3](#ing-10-3)).

<a id="ing-02"></a>
### ING-02 Change detection and duplicates

- <a id="ing-02-1"></a>**ING-02.1** A known local path with the same size and modification time is unchanged. SharePoint uses the `etag` instead ([ING-13.2](#ing-13-2)). The scan does not hash files, so scans stay fast and a sample run does not read the whole archive.
- <a id="ing-02-2"></a>**ING-02.2** A new path, or a known path with a different size or time, becomes `new`. [CMD-09](application.md#cmd-09) then hashes it with streaming `sha256`. If the hash equals the stored one and every chunk has an embedding, the file goes straight back to `done` without re-extraction.
- <a id="ing-02-3"></a>**ING-02.3** If another file already holds the same hash and is not `failed`, the file is `skipped` with `duplicate_of` set to that file. The check runs in [CMD-09](application.md#cmd-09) under an advisory lock on the hash, and adds to the scan's duplicate count. Which copy is kept depends on processing order ([RISK-13](../plan.md#risk-13)).
- <a id="ing-02-4"></a>**ING-02.4** Files that disappear from a local source are not detected in v1. SharePoint deletions arrive in the delta listing and are only logged.

<a id="ing-03"></a>
### ING-03 Routing by type

- <a id="ing-03-1"></a>**ING-03.1** `docx` goes to [ADP-04](overview.md#adp-04), `pdf` to [ADP-03](overview.md#adp-03), and `eml` and `msg` to [ADP-05](overview.md#adp-05).

<a id="ing-04"></a>
### ING-04 Extraction

- <a id="ing-04-1"></a>**ING-04.1** The extractor returns text per page for PDFs and one block in reading order otherwise, plus a title from the document properties, the PDF metadata or the e-mail subject, and otherwise the first line. Word tables are flattened row by row; headers and footers are dropped.
- <a id="ing-04-2"></a>**ING-04.2** E-mail `From`, `To`, `Date` and `Subject` become `file` entries ([META-01.2](data-model.md#meta-01-2)): `Date` for `doc_date`, `Subject` for `title`, `From` for `owner` ([OQ-06](../plan.md#oq-06)). Attachment names go under `extra`; attachments are not extracted ([OQ-02](../plan.md#oq-02)). Word `core.xml` and PDF metadata author and creation date become `file` entries for `owner` and `doc_date`.
- <a id="ing-04-3"></a>**ING-04.3** A password-protected file is a permanent error with reason `encrypted`. A PDF averaging fewer than `PDF_MIN_CHARS_PER_PAGE` non-space characters per page has no usable text layer and is `skipped` with reason `no_text_layer`, because there is no OCR for now ([SCOPE-03.7](../README.md#scope-03-7)). Any other file with no text is `skipped` with reason `no_text`.

<a id="ing-05"></a>
### ING-05 OCR

**Retired.** No OCR for now; scanned PDFs are skipped ([ING-04.3](#ing-04-3), [SCOPE-03.7](../README.md#scope-03-7)).

<a id="ing-06"></a>
### ING-06 Chunking

- <a id="ing-06-1"></a>**ING-06.1** Token counts use `tiktoken` with the embedding model's encoding ([ADP-21](overview.md#adp-21)). The target is `CHUNK_TOKENS` with `CHUNK_OVERLAP` tokens of overlap, split at paragraph, then sentence, then token boundaries. A PDF chunk records the page it starts on.
- <a id="ing-06-2"></a>**ING-06.2** For e-mail, a header line with sender, recipients, date and subject is prepended to the first chunk.
- <a id="ing-06-3"></a>**ING-06.3** The document, its chunks and its annotations are written in one transaction, so a crash never leaves half a document.

<a id="ing-07"></a>
### ING-07 Metadata during extraction

- <a id="ing-07-1"></a>**ING-07.1** [CMD-09](application.md#cmd-09) applies the `file` entries, then the path layer ([LAY-01](#lay-01)), then the regex layer ([LAY-02](#lay-02)), then computes the columns ([META-02](data-model.md#meta-02)).

<a id="ing-08"></a>
### ING-08 Embedding

- <a id="ing-08-1"></a>**ING-08.1** Batches of `EMBED_BATCH` chunk texts go to the Azure AI Foundry deployment `EMBED_DEPLOYMENT` with `dimensions = EMBED_DIMENSIONS` ([ADP-20](overview.md#adp-20), [ADR-14](decisions.md#adr-14)). Each vector is written to its chunk by ID.
- <a id="ing-08-2"></a>**ING-08.2** The file becomes `done` when none of its chunks lacks an embedding.
- <a id="ing-08-3"></a>**ING-08.3** Token usage from each response is logged per file, for the cost figures of [ING-10.3](#ing-10-3).

<a id="ing-09"></a>
### ING-09 Vector index build

- <a id="ing-09-1"></a>**ING-09.1** No HNSW index exists during the first bulk load. Until it is built, vector mode uses an exact scan, which is correct but slow.
- <a id="ing-09-2"></a>**ING-09.2** After the load, [CMD-07](application.md#cmd-07) builds it with `CREATE INDEX CONCURRENTLY`, `maintenance_work_mem` sized from [DEP-03](overview.md#dep-03), and parallel maintenance workers. Build time and peak memory are recorded ([SC-10.2](../success-criteria.md#sc-10-2)).
- <a id="ing-09-3"></a>**ING-09.3** Once it exists, Postgres maintains it for chunks added later.

<a id="ing-10"></a>
### ING-10 Sample mode

- <a id="ing-10-1"></a>**ING-10.1** A scan with `sample_bytes` set, 2 to 5 GB, queues files in the order of `md5(path)` until the budget is reached. This order is deterministic and spreads the sample across folders. Remaining files stay `new` for a later full scan.
- <a id="ing-10-2"></a>**ING-10.2** The panel's sample switch sets `sample_bytes` for the next scan ([CMD-02](application.md#cmd-02)).
- <a id="ing-10-3"></a>**ING-10.3** `docstore report --scan <id>` prints the throughput per stage, tokens embedded, tokens per minute against `EMBED_TPM_LIMIT`, the embedding cost, skipped files by extension, PDFs without a text layer with their page count, and the 50 GB extrapolation required by [SC-07](../success-criteria.md#sc-07).

<a id="ing-11"></a>
### ING-11 Pause and resume

- <a id="ing-11-1"></a>**ING-11.1** [CMD-03](application.md#cmd-03) sets the flag, and the workflows react as in [WF-01.4](#wf-01-4).

<a id="ing-12"></a>
### ING-12 Retries and failures

- <a id="ing-12-1"></a>**ING-12.1** Automatic retries as in [WF-01.2](#wf-01-2). After the last attempt the file is `failed` with stage, error and attempts.
- <a id="ing-12-2"></a>**ING-12.2** Manual retry through [CMD-04](application.md#cmd-04).

<a id="ing-13"></a>
### ING-13 SharePoint

- <a id="ing-13-1"></a>**ING-13.1** Listing uses Graph `GET /drives/{drive_id}/root/delta` ([ADP-19](overview.md#adp-19)). The first scan starts without a token; later scans start from the `delta_link` saved in `sources.sync_state` ([TBL-01](data-model.md#tbl-01)), so only changed items are listed. Folders are traversed by the delta call itself.
- <a id="ing-13-2"></a>**ING-13.2** A known `remote_id` whose `cTag` equals `files.etag` is unchanged. The stored `path` is the library name, then `parentReference.path` below the drive root, then the item name, so path rules ([LAY-01](#lay-01)) work on SharePoint as on local folders.
- <a id="ing-13-3"></a>**ING-13.3** Content is downloaded in [CMD-09](application.md#cmd-09) through the `fetch` method of [PORT-01](overview.md#port-01) into memory, or a temporary file above 50 MB. The command then computes `sha256` and runs the duplicate check ([ING-02.3](#ing-02-3)) before extraction.
- <a id="ing-13-4"></a>**ING-13.4** `createdBy.user.displayName`, `lastModifiedDateTime` and the columns named in `settings.column_map` ([TBL-01.2](data-model.md#tbl-01-2)) become `file` entries. Columns are read from the item's `listItem.fields`.
- <a id="ing-13-5"></a>**ING-13.5** Graph throttling (429 or 503 with `Retry-After`) is a transient error, handled as in [WF-01.6](#wf-01-6).

## Metadata layers

<a id="lay-01"></a>
### LAY-01 Path layer

- <a id="lay-01-1"></a>**LAY-01.1** `rules/path_rules.yaml` lists named regular expressions over the path relative to the source root. Named groups map to fields:

  ```yaml
  - name: clients_year
    pattern: '^Clients/(?P<client>[^/]+)/(?P<year>\d{4})/'
    confidence: 0.9
  ```

- <a id="lay-01-2"></a>**LAY-01.2** For each field, the first matching rule wins. A `year` group gives a `doc_date` entry of `YYYY-01-01` with `precision: year`.

<a id="lay-02"></a>
### LAY-02 Regex layer

- <a id="lay-02-1"></a>**LAY-02.1** `rules/regex_rules.yaml` runs over the first 2,000 characters of the text.
- <a id="lay-02-2"></a>**LAY-02.2** Dates in Polish and English forms, such as `12.03.2007`, `12 marca 2007`, `March 12, 2007` and ISO dates. The first date found gives a `doc_date` entry with confidence 0.6.
- <a id="lay-02-3"></a>**LAY-02.3** Keywords give `doc_type` from a fixed list, until [OQ-07](../plan.md#oq-07) is answered: `invoice`, `contract`, `letter`, `email`, `court_filing`, `memo`, `other`. For example `faktura` or `invoice` gives `invoice`, and `umowa`, `agreement` or `contract` gives `contract`. Every e-mail gets `email` as a `file` entry.
- <a id="lay-02-4"></a>**LAY-02.4** Identifiers such as invoice numbers (`Faktura VAT nr`, `Invoice No.`) go under `extra`.

<a id="lay-03"></a>
### LAY-03 LLM layer

**Retired.** No LLM for now ([ADR-12](decisions.md#adr-12)).

## LLM enrichment contract

<a id="llm-01"></a>
### LLM-01 Endpoint and input

**Retired.** No LLM for now ([ADR-12](decisions.md#adr-12)).

<a id="llm-02"></a>
### LLM-02 Output schema

**Retired.** No LLM for now ([ADR-12](decisions.md#adr-12)). The `doc_type` list moved to [LAY-02.3](#lay-02-3).

<a id="llm-03"></a>
### LLM-03 Validation and provenance

**Retired.** No LLM for now ([ADR-12](decisions.md#adr-12)).

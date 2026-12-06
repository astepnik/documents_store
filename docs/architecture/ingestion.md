# Ingestion

Ingestion runs as DBOS workflows on Postgres-backed queues ([ADR-02](decisions.md#adr-02)). Each workflow step calls one command ([CMD-08](application.md#cmd-08) to [CMD-13](application.md#cmd-13)), and the per-file status the panel shows is owned by [STS-01](data-model.md#sts-01).

```mermaid
flowchart LR
  scan[Scan workflow] -->|new or changed file| ext[File workflow: extract]
  ext -->|text found| emb[Embed workflow]
  ext -->|no text layer| ocr[OCR workflow]
  ocr --> emb
  emb --> done((done))
  done -.->|"--enrich"| enr[Enrich workflow]
```

## Workflows and queues

<a id="wf-01"></a>
### WF-01 Queues and durability

| Queue | Default concurrency | Service |
|---|---|---|
| `scan` | 1 | [SVC-04](overview.md#svc-04) |
| `extract` | vCPU count minus 2 | [SVC-04](overview.md#svc-04) |
| `ocr` | 2 | [SVC-04](overview.md#svc-04) |
| `embed` | 2 | [SVC-05](overview.md#svc-05) |
| `enrich` | 4 | [SVC-06](overview.md#svc-06) |

- <a id="wf-01-1"></a>**WF-01.1** Workflow IDs are deterministic: `scan:{scan_id}`, `file:{file_id}:{sha256}:{retry}`, `ocr:{file_id}:{sha256}:{retry}`, `embed:{file_id}:{sha256}:{retry}` and `enrich:{doc_id}:{prompt_version}`. Enqueueing an ID that already exists does nothing, which makes re-runs idempotent. `retry` starts at 0 and is raised only by [CMD-04](application.md#cmd-04).
- <a id="wf-01-2"></a>**WF-01.2** Each step is a DBOS step that DBOS retries up to `MAX_ATTEMPTS` times with exponential backoff, for transient errors only ([XC-05](overview.md#xc-05)). A permanent error, or the last failed attempt, runs [CMD-13](application.md#cmd-13).
- <a id="wf-01-3"></a>**WF-01.3** After a crash, DBOS resumes each pending workflow from its last completed step when its worker restarts. Each worker service runs with a stable executor ID so its own workflows are recovered.
- <a id="wf-01-4"></a>**WF-01.4** Before its main step, each workflow reads its stage's `paused` flag ([TBL-06](data-model.md#tbl-06)). While paused it sleeps durably for 10 s and checks again. Steps already running finish.
- <a id="wf-01-5"></a>**WF-01.5** Queue concurrency comes from `QUEUE_CONCURRENCY_<QUEUE>` ([XC-03](overview.md#xc-03)).

<a id="wf-02"></a>
### WF-02 Scan workflow

- <a id="wf-02-1"></a>**WF-02.1** Queue `scan`, started by [CMD-02](application.md#cmd-02). It walks the source through [PORT-01](overview.md#port-01) in pages of 1,000 files ([ING-01](#ing-01)).
- <a id="wf-02-2"></a>**WF-02.2** For each page it hashes new and changed files, calls [CMD-08](application.md#cmd-08), and enqueues [WF-03](#wf-03) for each file returned.
- <a id="wf-02-3"></a>**WF-02.3** In sample mode it stops enqueueing once the queued bytes reach the budget ([ING-10](#ing-10)). It finishes by setting `finished_at` on the scan.

<a id="wf-03"></a>
### WF-03 File workflow

- <a id="wf-03-1"></a>**WF-03.1** Queue `extract`. One step runs [CMD-09](application.md#cmd-09). Then: `extracted` enqueues [WF-04](#wf-04); `needs_ocr` enqueues [WF-05](#wf-05); `skipped` ends.

<a id="wf-04"></a>
### WF-04 Embed workflow

- <a id="wf-04-1"></a>**WF-04.1** Queue `embed`. It repeats [CMD-10](application.md#cmd-10), one step per batch, until the file is `done`.

<a id="wf-05"></a>
### WF-05 OCR workflow

- <a id="wf-05-1"></a>**WF-05.1** Queue `ocr`. One step runs [CMD-11](application.md#cmd-11), then it enqueues [WF-04](#wf-04).

<a id="wf-06"></a>
### WF-06 Enrich workflow

- <a id="wf-06-1"></a>**WF-06.1** Queue `enrich`, started by [CMD-06](application.md#cmd-06). One step runs [CMD-12](application.md#cmd-12). It does not change the file status.

## Pipeline steps

<a id="ing-01"></a>
### ING-01 Scan

- <a id="ing-01-1"></a>**ING-01.1** Walk the source recursively and record path, size and modification time. Hidden and system files, such as names starting with `.` or `~$`, are ignored.
- <a id="ing-01-2"></a>**ING-01.2** The kind comes from the extension: `.pdf`, `.docx`, `.txt`, `.eml`, `.msg`. Any other file is recorded as `skipped` with reason `unsupported_type`.

<a id="ing-02"></a>
### ING-02 Change detection and duplicates

- <a id="ing-02-1"></a>**ING-02.1** A known path with the same size and modification time is unchanged and is not hashed again.
- <a id="ing-02-2"></a>**ING-02.2** A new path, or a known path with a different size or time, is hashed with streaming `sha256`. The same hash as before means unchanged; a different hash means changed, and the file goes back to `new`.
- <a id="ing-02-3"></a>**ING-02.3** If another file already holds the same hash and is not `failed`, the file is `skipped` with `duplicate_of` set to that file.
- <a id="ing-02-4"></a>**ING-02.4** Files that disappear from the source are not detected in v1.

<a id="ing-03"></a>
### ING-03 Routing by type

- <a id="ing-03-1"></a>**ING-03.1** `pdf` goes to [ADP-03](overview.md#adp-03), `docx` to [ADP-04](overview.md#adp-04), `eml` and `msg` to [ADP-05](overview.md#adp-05), and `txt` to [ADP-06](overview.md#adp-06).

<a id="ing-04"></a>
### ING-04 Extraction

- <a id="ing-04-1"></a>**ING-04.1** The extractor returns text per page for PDFs and one block otherwise, plus a title from file properties, PDF metadata, the e-mail subject or the first line.
- <a id="ing-04-2"></a>**ING-04.2** E-mail `From`, `To`, `Date` and `Subject` become `file` entries ([META-01.2](data-model.md#meta-01-2)): `Date` for `doc_date`, `Subject` for `title`, `From` for `owner` ([OQ-06](../plan.md#oq-06)). Attachment names go under `extra` ([OQ-02](../plan.md#oq-02)).
- <a id="ing-04-3"></a>**ING-04.3** A password-protected file is a permanent error with reason `encrypted`. A file with no text, other than a PDF, is `skipped` with reason `no_text`.

<a id="ing-05"></a>
### ING-05 OCR

- <a id="ing-05-1"></a>**ING-05.1** A PDF averaging fewer than `OCR_MIN_CHARS_PER_PAGE` non-space characters per page goes to `needs_ocr`.
- <a id="ing-05-2"></a>**ING-05.2** [CMD-11](application.md#cmd-11) runs OCRmyPDF with `--skip-text` and `-l pol+eng` into a temporary file, then extracts that file as in [ING-04](#ing-04). The document records `extra.ocr = true`.
- <a id="ing-05-3"></a>**ING-05.3** Image files such as JPEG and TIFF are out of scope ([ING-01.2](#ing-01-2)).

<a id="ing-06"></a>
### ING-06 Chunking

- <a id="ing-06-1"></a>**ING-06.1** Token counts use the bge-m3 tokenizer ([PORT-04](overview.md#port-04)). The target is `CHUNK_TOKENS` with `CHUNK_OVERLAP` tokens of overlap, split at paragraph, then sentence, then token boundaries.
- <a id="ing-06-2"></a>**ING-06.2** For e-mail, a header line with sender, recipients, date and subject is prepended to the first chunk.
- <a id="ing-06-3"></a>**ING-06.3** The document, its chunks and its annotations are written in one transaction, so a crash never leaves half a document.

<a id="ing-07"></a>
### ING-07 Metadata during extraction

- <a id="ing-07-1"></a>**ING-07.1** [CMD-09](application.md#cmd-09) applies the `file` entries, then the path layer ([LAY-01](#lay-01)), then the regex layer ([LAY-02](#lay-02)), then computes the columns ([META-02](data-model.md#meta-02)).

<a id="ing-08"></a>
### ING-08 Embedding

- <a id="ing-08-1"></a>**ING-08.1** Batches of `EMBED_BATCH` chunk texts go to TEI ([ADP-10](overview.md#adp-10)), and each vector is written to its chunk by ID.
- <a id="ing-08-2"></a>**ING-08.2** The file becomes `done` when none of its chunks lacks an embedding.

<a id="ing-09"></a>
### ING-09 Vector index build

- <a id="ing-09-1"></a>**ING-09.1** No HNSW index exists during the first bulk load. Until it is built, vector mode uses an exact scan, which is correct but slow.
- <a id="ing-09-2"></a>**ING-09.2** After the load, [CMD-07](application.md#cmd-07) builds it with `CREATE INDEX CONCURRENTLY`, `maintenance_work_mem` sized from [DEP-03](overview.md#dep-03), and parallel maintenance workers. Build time and peak memory are recorded ([SC-10.2](../success-criteria.md#sc-10-2)).
- <a id="ing-09-3"></a>**ING-09.3** Once it exists, Postgres maintains it for chunks added later.

<a id="ing-10"></a>
### ING-10 Sample mode

- <a id="ing-10-1"></a>**ING-10.1** A scan with `sample_bytes` set, 2 to 5 GB, queues files in the order of `md5(path)` until the budget is reached. This order is deterministic and spreads the sample across folders. Remaining files stay `new` for a later full scan.
- <a id="ing-10-2"></a>**ING-10.2** The panel's sample switch sets `sample_bytes` for the next scan ([CMD-02](application.md#cmd-02)).
- <a id="ing-10-3"></a>**ING-10.3** `docstore report --scan <id>` prints the throughput figures and the 50 GB extrapolation required by [SC-07](../success-criteria.md#sc-07).

<a id="ing-11"></a>
### ING-11 Pause and resume

- <a id="ing-11-1"></a>**ING-11.1** [CMD-03](application.md#cmd-03) sets the flag, and the workflows react as in [WF-01.4](#wf-01-4).

<a id="ing-12"></a>
### ING-12 Retries and failures

- <a id="ing-12-1"></a>**ING-12.1** Automatic retries as in [WF-01.2](#wf-01-2). After the last attempt the file is `failed` with stage, error and attempts.
- <a id="ing-12-2"></a>**ING-12.2** Manual retry through [CMD-04](application.md#cmd-04).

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
- <a id="lay-02-3"></a>**LAY-02.3** Keywords give `doc_type`, for example `faktura` or `invoice` gives `invoice`, and `umowa`, `agreement` or `contract` gives `contract`.
- <a id="lay-02-4"></a>**LAY-02.4** Identifiers such as invoice numbers (`Faktura VAT nr`, `Invoice No.`) go under `extra`.

<a id="lay-03"></a>
### LAY-03 LLM layer

- <a id="lay-03-1"></a>**LAY-03.1** Optional and run after `done`, as defined in [LLM-01](#llm-01) to [LLM-03](#llm-03).

## LLM enrichment contract

<a id="llm-01"></a>
### LLM-01 Endpoint and input

- <a id="llm-01-1"></a>**LLM-01.1** OpenAI-compatible chat completions at `LLM_BASE_URL` with model `LLM_MODEL` ([ADP-11](overview.md#adp-11)). The model and its host are open ([OQ-03](../plan.md#oq-03)).
- <a id="llm-01-2"></a>**LLM-01.2** The input is the file name and the first page of text, cut to 1,500 tokens. Temperature is 0. The response format is the JSON schema of [LLM-02](#llm-02).
- <a id="llm-01-3"></a>**LLM-01.3** The prompt is versioned by `PROMPT_VERSION`; changing the prompt text requires a new version.

<a id="llm-02"></a>
### LLM-02 Output schema

```json
{
  "doc_type": "invoice | contract | letter | email | court_filing | memo | other",
  "doc_date": "YYYY-MM-DD or null",
  "client": "string or null",
  "summary": "at most two sentences",
  "confidence": {"doc_type": 0.0, "doc_date": 0.0, "client": 0.0}
}
```

- <a id="llm-02-1"></a>**LLM-02.1** The `doc_type` values are a default until [OQ-07](../plan.md#oq-07) is answered. `summary` gets confidence 0.5.

<a id="llm-03"></a>
### LLM-03 Validation and provenance

- <a id="llm-03-1"></a>**LLM-03.1** A response that fails the schema is retried once. If it fails again, the document gets `extra.enrich_error` and no `llm` entries.
- <a id="llm-03-2"></a>**LLM-03.2** Valid values are written as `llm` entries with model and prompt version ([META-01.3](data-model.md#meta-01-3)). They never replace a higher-ranked source ([META-02](data-model.md#meta-02)).
- <a id="llm-03-3"></a>**LLM-03.3** Re-running with the same prompt version skips documents already enriched with it, through `enrich_version` and the workflow ID ([WF-01.1](#wf-01-1)).

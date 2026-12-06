# Plan

## Order of work

Each step ends when its "done when" checks pass. Steps follow the handoff order, with the MCP server inserted as [STEP-05](#step-05).

<a id="step-01"></a>
### STEP-01 Skeleton

- <a id="step-01-1"></a>**STEP-01.1** Build: compose file with postgres, tei, panel and migrate ([SVC-01](architecture/overview.md#svc-01), [SVC-02](architecture/overview.md#svc-02), [SVC-03](architecture/overview.md#svc-03), [SVC-07](architecture/overview.md#svc-07)); schema and roles ([TBL-01](architecture/data-model.md#tbl-01) to [TBL-09](architecture/data-model.md#tbl-09)); DBOS initialised; basic auth on an empty panel ([F-15](features.md#f-15)).
- <a id="step-01-2"></a>**STEP-01.2** Verify the pinned versions: pgvector at least 0.8 ([TBL-05.2](architecture/data-model.md#tbl-05-2)), and DBOS per-service queue selection ([RISK-08](#risk-08)).
- <a id="step-01-3"></a>**STEP-01.3** Done when: `docker compose up` gives a healthy stack, migrations run twice without change, and the read-only role test of [SC-08.2](success-criteria.md#sc-08-2) passes.

<a id="step-02"></a>
### STEP-02 Scan, extract and deterministic metadata

- <a id="step-02-1"></a>**STEP-02.1** Build: sources from the CLI ([F-01.1](features.md#f-01-1)), scan and change detection ([F-02](features.md#f-02)), extraction for PDF, DOCX, plain text, `.eml` and `.msg` with chunking ([F-03](features.md#f-03)), path and regex metadata ([F-04](features.md#f-04)).
- <a id="step-02-2"></a>**STEP-02.2** Done when: a small test folder reaches `extracted` with documents, chunks and path and regex metadata, and a second scan is a no-op ([SC-03.2](success-criteria.md#sc-03-2)).

<a id="step-03"></a>
### STEP-03 Embedding and sample run

- <a id="step-03-1"></a>**STEP-03.1** Build: embed worker through TEI ([F-05](features.md#f-05)), sample mode and throughput report ([F-06.4](features.md#f-06-4)).
- <a id="step-03-2"></a>**STEP-03.2** Done when: [SC-01](success-criteria.md#sc-01) and [SC-07](success-criteria.md#sc-07) pass on a 2 to 5 GB sample, and the report has been shown to the user.

<a id="step-04"></a>
### STEP-04 Search and the first two tabs

- <a id="step-04-1"></a>**STEP-04.1** Build: `search`, `read` and `list_path` with RRF ([F-08](features.md#f-08)), the Ingestion tab ([F-07](features.md#f-07)) with pause, resume and retry ([F-06](features.md#f-06)), and the Search tab.
- <a id="step-04-2"></a>**STEP-04.2** Done when: [SC-02](success-criteria.md#sc-02), [SC-03.1](success-criteria.md#sc-03-1), [SC-04](success-criteria.md#sc-04) and [SC-05](success-criteria.md#sc-05) pass.

<a id="step-05"></a>
### STEP-05 MCP server

- <a id="step-05-1"></a>**STEP-05.1** Build: the read-only MCP server over the same query functions ([F-13](features.md#f-13)).
- <a id="step-05-2"></a>**STEP-05.2** Done when: [SC-08](success-criteria.md#sc-08) and [SC-09](success-criteria.md#sc-09) pass.

<a id="step-06"></a>
### STEP-06 Document view, annotation edits and Sources tab

- <a id="step-06-1"></a>**STEP-06.1** Build: document view and manual edits ([F-09](features.md#f-09)), and the Sources tab ([F-01.2](features.md#f-01-2)).
- <a id="step-06-2"></a>**STEP-06.2** Done when: a manual edit changes search filters at once and is kept when automatic layers run again.

<a id="step-07"></a>
### STEP-07 OCR path

- <a id="step-07-1"></a>**STEP-07.1** Build: the `needs_ocr` route and the OCR queue ([F-10](features.md#f-10)).
- <a id="step-07-2"></a>**STEP-07.2** Done when: scanned PDFs in the sample reach `done`, and OCR throughput is added to the [SC-07](success-criteria.md#sc-07) report.

<a id="step-08"></a>
### STEP-08 LLM enrichment

- <a id="step-08-1"></a>**STEP-08.1** Needs [OQ-03](#oq-03) and [OQ-07](#oq-07) answered first.
- <a id="step-08-2"></a>**STEP-08.2** Build: the enrichment worker started with `--enrich`, resumable ([F-11](features.md#f-11)).
- <a id="step-08-3"></a>**STEP-08.3** Done when: [SC-11](success-criteria.md#sc-11) passes.

<a id="step-09"></a>
### STEP-09 Full run and evaluation

- <a id="step-09-1"></a>**STEP-09.1** Starts only after the user has seen the [SC-07](success-criteria.md#sc-07) report.
- <a id="step-09-2"></a>**STEP-09.2** Build: full run of about 50 GB, then the HNSW index ([F-12](features.md#f-12)); move to the serving VM ([DEP-02](architecture/overview.md#dep-02)).
- <a id="step-09-3"></a>**STEP-09.3** Done when: [SC-10](success-criteria.md#sc-10) and [SC-06](success-criteria.md#sc-06) are reported.

<a id="step-10"></a>
### STEP-10 Chat tab (later)

- <a id="step-10-1"></a>**STEP-10.1** Build the chat tab ([F-14](features.md#f-14)) after testing the tool-call quality of the chosen model ([RISK-03](#risk-03)).

## Risks

| ID | Risk | Mitigation |
|---|---|---|
| <a id="risk-01"></a>RISK-01 | The scan share and the language mix are unknown, and they decide OCR time. | Measure the OCR share in the sample ([SC-07.1](success-criteria.md#sc-07-1)) and extrapolate before the full run. |
| <a id="risk-02"></a>RISK-02 | The cloud provider and region are not chosen. | Keep adapters provider-agnostic ([ADP-02](architecture/overview.md#adp-02)) and state VM needs as requirements ([DEP-01](architecture/overview.md#dep-01)); pick instance types once known ([OQ-04](#oq-04)). |
| <a id="risk-03"></a>RISK-03 | Small local models are unreliable at tool calling. | Test tool-call quality early, or use an API model for chat ([STEP-10](#step-10)). |
| <a id="risk-04"></a>RISK-04 | The HNSW index over millions of chunks needs a lot of memory. | Check free memory against [DEP-03](architecture/overview.md#dep-03) before [CMD-07](architecture/application.md#cmd-07). |
| <a id="risk-05"></a>RISK-05 | Retrieval quality is unmeasured. | Write the test queries early ([SC-06.1](success-criteria.md#sc-06-1)) and compare modes. |
| <a id="risk-06"></a>RISK-06 | The trigram index on chunk text may be several times the text size (estimate). | Measure it on the sample. If too large, limit fuzzy mode to file name and client and tell the user ([QRY-01.4](architecture/application.md#qry-01-4)). |
| <a id="risk-07"></a>RISK-07 | One 24 GB GPU is shared by TEI and a self-hosted enrichment LLM. | Run enrichment after embedding, or use an external endpoint ([OQ-03](#oq-03)). |
| <a id="risk-08"></a>RISK-08 | Each worker service must dequeue only its own DBOS queues. | Verify against the pinned DBOS version in [STEP-01](#step-01). Fallback: one worker service on all queues, with per-queue concurrency limits ([WF-01](architecture/ingestion.md#wf-01)). |

## Open questions

| ID | Question | Needed by | Default until answered |
|---|---|---|---|
| <a id="oq-01"></a>OQ-01 | Are PST or mbox archives in scope? One file would then hold many documents. | [STEP-02](#step-02) | Out of scope; such files are `skipped` with reason `unsupported_type`. |
| <a id="oq-02"></a>OQ-02 | Should e-mail attachments become documents of their own? | [STEP-02](#step-02) | Body and headers only; attachment names are kept in metadata. |
| <a id="oq-03"></a>OQ-03 | Which enrichment model, and where does it run: self-hosted vLLM or an external API? An external API sends first pages off the VM. | [STEP-08](#step-08) | No enrichment. |
| <a id="oq-04"></a>OQ-04 | Cloud provider, region and instance types. | First cloud deploy | Local compose only. |
| <a id="oq-05"></a>OQ-05 | Are the full-run targets right: at most 1% failed files and p95 search latency of 2 s ([SC-10](success-criteria.md#sc-10))? | [STEP-09](#step-09) | Use the stated targets. |
| <a id="oq-06"></a>OQ-06 | What does `owner` mean: file-system owner, e-mail sender or a person from the path? | [STEP-02](#step-02) | Path rule if one defines it, otherwise the e-mail sender, otherwise empty. |
| <a id="oq-07"></a>OQ-07 | Which `doc_type` values? | [STEP-08](#step-08) | `invoice`, `contract`, `letter`, `email`, `court_filing`, `memo`, `other` ([LLM-02](architecture/ingestion.md#llm-02)). |

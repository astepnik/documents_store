# Plan

## Order of work

Steps are listed in the order of work; their numbers are IDs, not positions ([CONV-01.1](README.md#conv-01-1)). Each step ends when its "done when" checks pass. The MCP server is [STEP-05](#step-05) and the SharePoint source is [STEP-11](#step-11).

Status on 2026-12-06: the first code version covers [STEP-01](#step-01), [STEP-02](#step-02), [STEP-04](#step-04) and [STEP-05](#step-05), the code of [STEP-03](#step-03), and the read-only document view of [STEP-06](#step-06). It is tested against Postgres with a fake embedder; nothing has run against Azure or the firm's files yet. Manual annotation edits ([CMD-05](architecture/application.md#cmd-05)) and [STEP-11](#step-11) are not built.

<a id="step-01"></a>
### STEP-01 Skeleton

- <a id="step-01-1"></a>**STEP-01.1** Build: compose file with postgres, panel and migrate ([SVC-01](architecture/overview.md#svc-01), [SVC-03](architecture/overview.md#svc-03), [SVC-07](architecture/overview.md#svc-07)); schema and roles ([TBL-01](architecture/data-model.md#tbl-01) to [TBL-09](architecture/data-model.md#tbl-09)); DBOS initialised; basic auth on an empty panel ([F-15](features.md#f-15)).
- <a id="step-01-2"></a>**STEP-01.2** Verify on the VM: pgvector at least 0.8 ([TBL-05.2](architecture/data-model.md#tbl-05-2)), DBOS per-service queue selection ([RISK-08](#risk-08)), and one embedding call to the Azure deployment with the managed identity ([XC-06](architecture/overview.md#xc-06)).
- <a id="step-01-3"></a>**STEP-01.3** Done when: `docker compose up` gives a healthy stack, migrations run twice without change, and the read-only role test of [SC-08.2](success-criteria.md#sc-08-2) passes.

<a id="step-02"></a>
### STEP-02 Scan, extract and rule-based metadata from a local path

- <a id="step-02-1"></a>**STEP-02.1** Build: local sources from the CLI ([F-01.1](features.md#f-01-1)), scan and change detection ([F-02](features.md#f-02)), extraction of `.docx`, `.pdf`, `.eml` and `.msg` with chunking ([F-03](features.md#f-03)), rule-based metadata ([F-04](features.md#f-04)).
- <a id="step-02-2"></a>**STEP-02.2** Done when: a small test folder reaches `extracted` with documents, chunks and metadata, and a second scan is a no-op ([SC-03.2](success-criteria.md#sc-03-2)).

<a id="step-11"></a>
### STEP-11 SharePoint source

- <a id="step-11-1"></a>**STEP-11.1** Needs [OQ-11](#oq-11) answered: the sites and libraries, and the tenant admin's grant.
- <a id="step-11-2"></a>**STEP-11.2** Build: the SharePoint source with Graph delta listing, download and column mapping ([F-01.3](features.md#f-01-3), [F-02.3](features.md#f-02-3)).
- <a id="step-11-3"></a>**STEP-11.3** Done when: a test library ingests to `extracted`, and a second scan downloads nothing ([SC-03.5](success-criteria.md#sc-03-5)).

<a id="step-03"></a>
### STEP-03 Embedding and sample run

- <a id="step-03-1"></a>**STEP-03.1** Needs [OQ-10](#oq-10) answered: the embedding model and region.
- <a id="step-03-2"></a>**STEP-03.2** Build: the embed worker against Azure AI Foundry ([F-05](features.md#f-05)), sample mode and the throughput report ([F-06.4](features.md#f-06-4)).
- <a id="step-03-3"></a>**STEP-03.3** Done when: [SC-01](success-criteria.md#sc-01) and [SC-07](success-criteria.md#sc-07) pass on a 2 to 5 GB sample, and the report has been shown to the user.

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
- <a id="step-06-2"></a>**STEP-06.2** Done when: a manual edit changes search filters at once and is kept when the rule layers run again.

<a id="step-07"></a>
### STEP-07 OCR path

**Retired**: OCR is out of scope; scanned PDFs are skipped ([SCOPE-03.7](README.md#scope-03-7)).

<a id="step-08"></a>
### STEP-08 LLM enrichment

**Retired**: no LLM for now ([SCOPE-04.4](README.md#scope-04-4)).

<a id="step-09"></a>
### STEP-09 Full run and evaluation

- <a id="step-09-1"></a>**STEP-09.1** Starts only after the user has seen the [SC-07](success-criteria.md#sc-07) report.
- <a id="step-09-2"></a>**STEP-09.2** Build: full run of about 50 GB, then the HNSW index ([F-12](features.md#f-12)).
- <a id="step-09-3"></a>**STEP-09.3** Done when: [SC-10](success-criteria.md#sc-10) and [SC-06](success-criteria.md#sc-06) are reported.

<a id="step-10"></a>
### STEP-10 Chat tab (later)

- <a id="step-10-1"></a>**STEP-10.1** Build the chat tab ([F-14](features.md#f-14)) once an LLM is chosen, after testing its tool-call quality.

## Risks

| ID | Risk | Mitigation |
|---|---|---|
| <a id="risk-01"></a>RISK-01 | **Retired**: the scan share no longer matters, because OCR is out of scope ([SCOPE-03.7](README.md#scope-03-7)). | |
| <a id="risk-02"></a>RISK-02 | The VM size is not chosen. The region is ([OQ-04](#oq-04)). | State the VM needs as requirements ([DEP-01](architecture/overview.md#dep-01)) and size it after the sample run. |
| <a id="risk-03"></a>RISK-03 | **Retired**: no LLM for now, so tool-call quality is not tested yet ([STEP-10](#step-10)). | |
| <a id="risk-04"></a>RISK-04 | The HNSW index over millions of chunks needs a lot of memory. | Check free memory against [DEP-03](architecture/overview.md#dep-03) before [CMD-07](architecture/application.md#cmd-07). |
| <a id="risk-05"></a>RISK-05 | Retrieval quality is unmeasured. | Write the test queries early ([SC-06.1](success-criteria.md#sc-06-1)) and compare modes. |
| <a id="risk-06"></a>RISK-06 | The trigram index on chunk text may be several times the text size (estimate). | Measure it on the sample. If too large, limit fuzzy mode to file name and client and tell the user ([QRY-01.4](architecture/application.md#qry-01-4)). |
| <a id="risk-07"></a>RISK-07 | **Retired**: no GPU is used. | |
| <a id="risk-08"></a>RISK-08 | Each worker service must dequeue only its own DBOS queues. | Verify against the pinned DBOS version in [STEP-01](#step-01). Fallback: one worker service on all queues, with per-queue concurrency limits ([WF-01](architecture/ingestion.md#wf-01)). |
| <a id="risk-09"></a>RISK-09 | The embedding deployment's tokens-per-minute quota decides how long embedding takes ([DEP-03](architecture/overview.md#dep-03)). | Measure in the sample run ([SC-07.1](success-criteria.md#sc-07-1)), request a quota increase before the full run, and pace calls ([WF-01.6](architecture/ingestion.md#wf-01-6)). With a small quota a full pass takes days ([DEP-03](architecture/overview.md#dep-03)); a Data Zone Standard deployment in the EU usually has a larger quota but may process data anywhere in the EU. |
| <a id="risk-10"></a>RISK-10 | Chunk text and query text leave the VM for Azure AI Foundry. | Same tenant, a regional deployment in the chosen region, and the firm's sign-off on Azure's data terms ([OQ-10](#oq-10)). |
| <a id="risk-11"></a>RISK-11 | SharePoint access needs a tenant admin to grant the managed identity `Sites.Selected` and each site. Graph also throttles bulk downloads. | Ask early ([OQ-11](#oq-11)); honour `Retry-After` ([ADP-19](architecture/overview.md#adp-19)). |
| <a id="risk-13"></a>RISK-13 | Of two identical files, the one extracted first is kept and the other is `skipped` as its duplicate, so path metadata of the second copy is lost. | The skipped copy keeps `duplicate_of`; recording the other paths on the kept document is a later change. |
| <a id="risk-14"></a>RISK-14 | Availability of the embedding model, and its retirement date, in Poland Central and Germany West Central could not be checked against Microsoft's documentation while writing this. | Check both in the Foundry portal in [STEP-01.2](#step-01-2), before any embedding. |
| <a id="risk-12"></a>RISK-12 | Legacy `.doc` files and scanned PDFs, which are common in law-firm archives, are skipped. | Report skipped files by type and PDFs without a text layer in the sample ([SC-07.1](success-criteria.md#sc-07-1)), and ask [OQ-09](#oq-09). OCR is deferred ([OQ-13](#oq-13)); the scan count shows what it would add. |

## Open questions

| ID | Question | Needed by | Default until answered |
|---|---|---|---|
| <a id="oq-01"></a>OQ-01 | Are PST or mbox archives in scope? One file would then hold many documents. | [STEP-02](#step-02) | Out of scope; such files are `skipped` with reason `unsupported_type`. |
| <a id="oq-02"></a>OQ-02 | Should e-mail attachments become documents of their own? | [STEP-02](#step-02) | Body and headers only; attachment names are kept in metadata. |
| <a id="oq-03"></a>OQ-03 | **Retired**: no LLM for now ([SCOPE-04.4](README.md#scope-04-4)). | | |
| <a id="oq-04"></a>OQ-04 | Azure region, VM size and subscription. | [STEP-01](#step-01) | Region answered 2026-12-06: Poland Central, or Germany West Central (Frankfurt) if the model or quota is not available there. VM size: [DEP-01](architecture/overview.md#dep-01). |
| <a id="oq-05"></a>OQ-05 | Are the full-run targets right: at most 1% failed files and p95 search latency of 2 s ([SC-10](success-criteria.md#sc-10))? | [STEP-09](#step-09) | Use the stated targets. |
| <a id="oq-06"></a>OQ-06 | What does `owner` mean: the e-mail sender, the SharePoint author, or a person from the path? | [STEP-02](#step-02) | A path rule if one defines it; otherwise the e-mail sender or the SharePoint `createdBy` user; otherwise empty. |
| <a id="oq-07"></a>OQ-07 | Which `doc_type` values? | [STEP-02](#step-02) | The list in [LAY-02.3](architecture/ingestion.md#lay-02-3). |
| <a id="oq-08"></a>OQ-08 | Are PDFs in scope? | [STEP-02](#step-02) | Answered 2026-12-06: yes, PDFs with a text layer ([SCOPE-02.1](README.md#scope-02-1)). Scans are [OQ-13](#oq-13). |
| <a id="oq-09"></a>OQ-09 | Are legacy Word `.doc` files in scope? They need a converter. | [STEP-03](#step-03) | No; `.doc` files are `skipped` and counted. |
| <a id="oq-10"></a>OQ-10 | Which embedding model, deployment type and region? Changing the model later means re-embedding everything. | [STEP-03](#step-03) | `text-embedding-3-large` with `dimensions = 1024`, as a regional Standard deployment in the VM's region ([ADR-14](architecture/decisions.md#adr-14)). |
| <a id="oq-11"></a>OQ-11 | Which SharePoint sites and libraries, and will a tenant admin grant the managed identity `Sites.Selected` on them? | [STEP-11](#step-11) | None until granted. |
| <a id="oq-12"></a>OQ-12 | Should live Exchange mailboxes be read through Graph? | [STEP-02](#step-02) | No; only `.eml` and `.msg` files. |
| <a id="oq-14"></a>OQ-14 | What is the deployment's tokens-per-minute quota? It is small. | [STEP-03](#step-03) | 150,000 tokens per minute in `EMBED_TPM_LIMIT` until measured; one embed worker ([WF-01.6](architecture/ingestion.md#wf-01-6)). |
| <a id="oq-13"></a>OQ-13 | Should scanned PDFs be OCRed? | | Answered 2026-12-06: no OCR for now ([SCOPE-03.7](README.md#scope-03-7)). Scanned PDFs are `skipped` with reason `no_text_layer` and counted ([ING-04.3](architecture/ingestion.md#ing-04-3)). If it comes back, Azure AI Document Intelligence (Read model) in the same region is the likely adapter. |

# Document search PoC: documentation

Architecture and acceptance documentation for the document search proof of concept. The scope is the implementation handoff of December 2026, with the user overrides listed in [SCOPE-04](#scope-04). Nothing is built yet; work starts at [STEP-01](plan.md#step-01).

## Reading order

1. This file: scope, assumptions and working rules.
2. [success-criteria.md](success-criteria.md): what "accepted" means.
3. [features.md](features.md): what the PoC does.
4. [plan.md](plan.md): order of work, risks and open questions.
5. Architecture: [overview](architecture/overview.md), [data model](architecture/data-model.md), [application](architecture/application.md), [ingestion](architecture/ingestion.md), [decisions](architecture/decisions.md).

## Conventions

<a id="conv-01"></a>
### CONV-01 Identifiers

- <a id="conv-01-1"></a>**CONV-01.1** Top-level items are `PREFIX-NN`; sub-items are `PREFIX-NN.M`. IDs are never renumbered or reused, and an ID's number says nothing about order.
- <a id="conv-01-2"></a>**CONV-01.2** An item that no longer applies stays in place, marked **Retired**, with a reason and a link to its replacement. Its sub-items are removed.

<a id="conv-02"></a>
### CONV-02 Anchors and links

- <a id="conv-02-1"></a>**CONV-02.1** Every item has an explicit HTML anchor: its ID in lower case with dots replaced by hyphens, for example `sc-01-2`. Generated heading slugs are never used as link targets.
- <a id="conv-02-2"></a>**CONV-02.2** Every mention of an ID is a relative Markdown link to its anchor. Bare IDs appear only in an item's own heading or bold label and inside code blocks.

<a id="conv-03"></a>
### CONV-03 One owner per fact

- <a id="conv-03-1"></a>**CONV-03.1** A fact is stated once, in the file that owns its prefix. Other files link to it with at most a short phrase.
- <a id="conv-03-2"></a>**CONV-03.2** Prefix ownership:

  | Prefixes | File |
  |---|---|
  | `CONV`, `GL`, `SCOPE`, `ASM`, `RULE` | this file |
  | `SC` | [success-criteria.md](success-criteria.md) |
  | `F` | [features.md](features.md) |
  | `STEP`, `RISK`, `OQ` | [plan.md](plan.md) |
  | `PRN`, `ARCH`, `SVC`, `PORT`, `ADP`, `MOD`, `XC`, `DEP` | [architecture/overview.md](architecture/overview.md) |
  | `TBL`, `STS`, `META` | [architecture/data-model.md](architecture/data-model.md) |
  | `CMD`, `QRY`, `MCP` | [architecture/application.md](architecture/application.md) |
  | `WF`, `ING`, `LAY`, `LLM` | [architecture/ingestion.md](architecture/ingestion.md) |
  | `ADR` | [architecture/decisions.md](architecture/decisions.md) |

<a id="conv-04"></a>
### CONV-04 Baseline

- <a id="conv-04-1"></a>**CONV-04.1** This is baseline 2, trimmed to the handoff scope on 2026-12-06 and narrowed the same day to embeddings only, on Azure, for Word, PDF, e-mail and SharePoint. The earlier, larger design (baseline 1) is in git history at commit `b3f3a95`. Its IDs are not carried over and must not be cited.

## Glossary

| ID | Term | Meaning |
|---|---|---|
| <a id="gl-01"></a>GL-01 | Source | A registered root to ingest from: a local path on the VM or a SharePoint document library ([TBL-01](architecture/data-model.md#tbl-01)). |
| <a id="gl-02"></a>GL-02 | Scan | One walk over a source that records files and queues work ([WF-02](architecture/ingestion.md#wf-02)). |
| <a id="gl-03"></a>GL-03 | File | One object found in a source; also the unit of ingestion status ([TBL-03](architecture/data-model.md#tbl-03)). |
| <a id="gl-04"></a>GL-04 | Document | The extracted, annotated content of one file ([TBL-04](architecture/data-model.md#tbl-04)). |
| <a id="gl-05"></a>GL-05 | Chunk | About 500 tokens of a document's text, with its full-text vector and embedding ([TBL-05](architecture/data-model.md#tbl-05)). |
| <a id="gl-06"></a>GL-06 | Stage | One of scan, extract and embed; each has its own queue ([WF-01](architecture/ingestion.md#wf-01)). |
| <a id="gl-07"></a>GL-07 | Annotation | A metadata field value with its source and confidence ([META-01](architecture/data-model.md#meta-01)). |
| <a id="gl-08"></a>GL-08 | Layer | One rule-based way of producing annotations: path or regex ([LAY-01](architecture/ingestion.md#lay-01), [LAY-02](architecture/ingestion.md#lay-02)). |
| <a id="gl-09"></a>GL-09 | Sample mode | A scan limited to a byte budget, used to measure throughput ([ING-10](architecture/ingestion.md#ing-10)). |
| <a id="gl-10"></a>GL-10 | RRF | Reciprocal rank fusion: combines rankings by summing 1 / (k + rank) ([QRY-01.5](architecture/application.md#qry-01-5)). |
| <a id="gl-11"></a>GL-11 | TEI | **Retired**: embeddings now come from Azure AI Foundry ([GL-14](#gl-14)). |
| <a id="gl-12"></a>GL-12 | DBOS | DBOS Transact, a Python library for durable workflows and queues stored in Postgres ([ADR-02](architecture/decisions.md#adr-02)). |
| <a id="gl-13"></a>GL-13 | MCP | Model Context Protocol; the read-only tool server for agents ([MCP-01](architecture/application.md#mcp-01)). |
| <a id="gl-14"></a>GL-14 | Azure AI Foundry | Azure's model service. The PoC calls one embedding deployment in it ([ADR-14](architecture/decisions.md#adr-14)). |
| <a id="gl-15"></a>GL-15 | Microsoft Graph | Microsoft's API for SharePoint and other Microsoft 365 data ([ADR-16](architecture/decisions.md#adr-16)). |

## Scope

<a id="scope-01"></a>
### SCOPE-01 Goal

Ingest an archive of Word documents, PDFs, e-mails and SharePoint content of about 50 GB, annotate each document with rule-based metadata, and make it searchable by full text, fuzzy match, embeddings and metadata filters. Design for growth to about 1 TB. A web panel shows and controls ingestion and lets users search. Agents use the same search through MCP ([F-13](features.md#f-13)). No LLM is used for now ([SCOPE-04.4](#scope-04-4)).

<a id="scope-02"></a>
### SCOPE-02 In scope for the PoC

- <a id="scope-02-1"></a>**SCOPE-02.1** File types: Word `.docx`, PDF with a text layer, and e-mail as `.eml` and `.msg` files ([OQ-08](plan.md#oq-08)). Every other type, and scanned PDFs, are recorded and skipped ([OQ-09](plan.md#oq-09), [OQ-13](plan.md#oq-13)).
- <a id="scope-02-2"></a>**SCOPE-02.2** Sources: a local path on the VM, and SharePoint Online document libraries read through Microsoft Graph ([F-01](features.md#f-01)).
- <a id="scope-02-3"></a>**SCOPE-02.3** Metadata fields: `title`, `doc_type`, `doc_date`, `client`, `owner`, each with source and confidence ([META-01](architecture/data-model.md#meta-01)).
- <a id="scope-02-4"></a>**SCOPE-02.4** The plan's steps that are neither retired nor marked later, starting at [STEP-01](plan.md#step-01).

<a id="scope-03"></a>
### SCOPE-03 Non-goals for v1

- <a id="scope-03-1"></a>**SCOPE-03.1** OCR tuning, a reranker, entity resolution or alias tables, facets, query rewriting.
- <a id="scope-03-2"></a>**SCOPE-03.2** A separate job-queue service, Redis or Celery ([ADR-02](architecture/decisions.md#adr-02)).
- <a id="scope-03-3"></a>**SCOPE-03.3** Multi-tenant or per-document access control. Access is controlled by authentication and database role only ([XC-01](architecture/overview.md#xc-01), [XC-02](architecture/overview.md#xc-02)).
- <a id="scope-03-4"></a>**SCOPE-03.4** Elasticsearch, Tantivy, LanceDB or any second search or vector store ([PRN-01](architecture/overview.md#prn-01)).
- <a id="scope-03-5"></a>**SCOPE-03.5** MCP tools that change data ([MCP-01](architecture/application.md#mcp-01)).
- <a id="scope-03-6"></a>**SCOPE-03.6** Any LLM: no enrichment and no chat for now ([SCOPE-04.4](#scope-04-4)).
- <a id="scope-03-7"></a>**SCOPE-03.7** OCR, for now ([OQ-13](plan.md#oq-13)). PDFs without a text layer are skipped and counted ([ING-04.3](architecture/ingestion.md#ing-04-3)), so the count is ready if OCR is added later.

<a id="scope-04"></a>
### SCOPE-04 User overrides to the handoff

The user changed the handoff in the places below. Everything else follows the handoff.

- <a id="scope-04-1"></a>**SCOPE-04.1** DBOS runs the durable ingestion workflows and queues, with its state in the same Postgres. It replaces the handoff's hand-written `FOR UPDATE SKIP LOCKED` claim loop ([ADR-02](architecture/decisions.md#adr-02)).
- <a id="scope-04-2"></a>**SCOPE-04.2** An MCP server is part of v1, reversing the handoff's non-goal ([ADR-03](architecture/decisions.md#adr-03)).
- <a id="scope-04-3"></a>**SCOPE-04.3** Hexagonal architecture in a light form, with commands and queries separated and mapped to the write and read-only database roles ([ADR-04](architecture/decisions.md#adr-04)).
- <a id="scope-04-4"></a>**SCOPE-04.4** No LLM for now; only embeddings. The handoff's enrichment worker and chat tab are out ([ADR-12](architecture/decisions.md#adr-12)).
- <a id="scope-04-5"></a>**SCOPE-04.5** Embeddings come from Azure AI Foundry. Everything else runs on one Azure VM ([ADR-14](architecture/decisions.md#adr-14), [ADR-15](architecture/decisions.md#adr-15)).
- <a id="scope-04-6"></a>**SCOPE-04.6** Content is Word documents, PDFs, e-mails and SharePoint ([SCOPE-02.1](#scope-02-1), [ADR-16](architecture/decisions.md#adr-16)).

## Assumptions

Confirm with the user if any turns out wrong.

| ID | Assumption | If wrong |
|---|---|---|
| <a id="asm-01"></a>ASM-01 | Runs on one Azure VM without a GPU. Embeddings come from an Azure AI Foundry deployment in the same subscription. | Revisit [DEP-01](architecture/overview.md#dep-01). |
| <a id="asm-02"></a>ASM-02 | The content is mostly Word documents, PDFs and e-mails, from file shares copied to the VM and from SharePoint. | Revisit [SCOPE-02.1](#scope-02-1) through [OQ-09](plan.md#oq-09); revisit OCR ([SCOPE-03.7](#scope-03-7)) if the sample shows many scanned PDFs. |
| <a id="asm-03"></a>ASM-03 | Text is Polish and English, so every component is language-agnostic or multilingual. | Revisit [ADR-01](architecture/decisions.md#adr-01) and [ADR-14](architecture/decisions.md#adr-14). |
| <a id="asm-04"></a>ASM-04 | One operator or a small team. Basic authentication is enough, but mandatory. | Revisit [XC-01](architecture/overview.md#xc-01). |
| <a id="asm-05"></a>ASM-05 | The cloud is Azure. Only the embedding adapter, the SharePoint adapter and the deployment are Azure-specific. Region and VM size are open. | See [OQ-04](plan.md#oq-04). |

## Working rules for the implementer

| ID | Rule |
|---|---|
| <a id="rule-01"></a>RULE-01 | Build exactly the scope of [SCOPE-02](#scope-02), in the order of the plan starting at [STEP-01](plan.md#step-01). Add no feature, service or refactor that is not listed. |
| <a id="rule-02"></a>RULE-02 | Take the narrowest reading of anything ambiguous. Ask the user before decisions that are expensive to reverse, such as the embedding model, and record them in the open questions of [plan.md](plan.md). |
| <a id="rule-03"></a>RULE-03 | Keep each service small and in plain Python. Parameterise all SQL; never build SQL from strings. |
| <a id="rule-04"></a>RULE-04 | Flag anything broken or risky in one line instead of silently working around it. |
| <a id="rule-05"></a>RULE-05 | Report measured sample-run throughput ([SC-07](success-criteria.md#sc-07)) before starting the full run ([STEP-09](plan.md#step-09)). |
| <a id="rule-06"></a>RULE-06 | Keep these docs in step with the code: a change in behaviour updates the item that owns it. |

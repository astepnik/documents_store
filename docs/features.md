# Features

Priority `poc` is built in the PoC; `later` is designed for but not built; `retired` no longer applies.

| ID | Feature | Priority | Serves | Built in |
|---|---|---|---|---|
| [F-01](#f-01) | Sources | poc | [SC-01](success-criteria.md#sc-01), [SC-03](success-criteria.md#sc-03) | [STEP-02](plan.md#step-02), [STEP-11](plan.md#step-11), [STEP-06](plan.md#step-06) |
| [F-02](#f-02) | Scan and change detection | poc | [SC-03](success-criteria.md#sc-03) | [STEP-02](plan.md#step-02), [STEP-11](plan.md#step-11) |
| [F-03](#f-03) | Text extraction and chunking | poc | [SC-01](success-criteria.md#sc-01) | [STEP-02](plan.md#step-02) |
| [F-04](#f-04) | Rule-based metadata | poc | [SC-04](success-criteria.md#sc-04) | [STEP-02](plan.md#step-02) |
| [F-05](#f-05) | Embeddings | poc | [SC-01](success-criteria.md#sc-01), [SC-05](success-criteria.md#sc-05) | [STEP-03](plan.md#step-03) |
| [F-06](#f-06) | Ingestion control | poc | [SC-02](success-criteria.md#sc-02), [SC-03](success-criteria.md#sc-03), [SC-07](success-criteria.md#sc-07) | [STEP-03](plan.md#step-03), [STEP-04](plan.md#step-04) |
| [F-07](#f-07) | Ingestion tab | poc | [SC-02](success-criteria.md#sc-02), [SC-07](success-criteria.md#sc-07) | [STEP-04](plan.md#step-04) |
| [F-08](#f-08) | Search, read and browse | poc | [SC-04](success-criteria.md#sc-04), [SC-05](success-criteria.md#sc-05), [SC-06](success-criteria.md#sc-06) | [STEP-04](plan.md#step-04) |
| [F-09](#f-09) | Document view and annotation edits | poc | none yet | [STEP-06](plan.md#step-06) |
| [F-10](#f-10) | OCR path | retired | | |
| [F-11](#f-11) | LLM enrichment | retired | | |
| [F-12](#f-12) | Vector index build | poc | [SC-10](success-criteria.md#sc-10) | [STEP-09](plan.md#step-09) |
| [F-13](#f-13) | MCP server | poc | [SC-09](success-criteria.md#sc-09) | [STEP-05](plan.md#step-05) |
| [F-14](#f-14) | Chat tab | later | none yet | [STEP-10](plan.md#step-10) |
| [F-15](#f-15) | Authentication and role separation | poc | [SC-08](success-criteria.md#sc-08) | [STEP-01](plan.md#step-01) |

<a id="f-01"></a>
### F-01 Sources

- <a id="f-01-1"></a>**F-01.1** Register a local path on the VM under a name, from the CLI ([CMD-01](architecture/application.md#cmd-01)).
- <a id="f-01-2"></a>**F-01.2** Sources tab: list sources with the last scan's new, changed, unchanged and duplicate counts ([QRY-06](architecture/application.md#qry-06)), add a source, and start a scan ([CMD-02](architecture/application.md#cmd-02)).
- <a id="f-01-3"></a>**F-01.3** Register a SharePoint Online document library by site URL and library name, from the CLI or the Sources tab ([CMD-01](architecture/application.md#cmd-01), [ADP-19](architecture/overview.md#adp-19)).

<a id="f-02"></a>
### F-02 Scan and change detection

- <a id="f-02-1"></a>**F-02.1** Walk a source and record every file with path, size and modification time ([WF-02](architecture/ingestion.md#wf-02), [ING-01](architecture/ingestion.md#ing-01)).
- <a id="f-02-2"></a>**F-02.2** Classify files as new, changed, unchanged or duplicate, and queue only new and changed ones ([ING-02](architecture/ingestion.md#ing-02), [CMD-08](architecture/application.md#cmd-08)).
- <a id="f-02-3"></a>**F-02.3** For SharePoint, list only changes since the last scan through Graph delta queries ([ING-13](architecture/ingestion.md#ing-13)).

<a id="f-03"></a>
### F-03 Text extraction and chunking

- <a id="f-03-1"></a>**F-03.1** Extract text from Word `.docx`, from PDFs with a text layer, keeping page numbers, and from `.eml` and `.msg` e-mails ([ING-03](architecture/ingestion.md#ing-03), [ING-04](architecture/ingestion.md#ing-04), [CMD-09](architecture/application.md#cmd-09)).
- <a id="f-03-2"></a>**F-03.2** Split text into chunks of about 500 tokens with full-text vectors ([ING-06](architecture/ingestion.md#ing-06)).
- <a id="f-03-3"></a>**F-03.3** Mark files that cannot be read as `failed` or `skipped` with a reason ([STS-01](architecture/data-model.md#sts-01)).

<a id="f-04"></a>
### F-04 Rule-based metadata

- <a id="f-04-1"></a>**F-04.1** Take fields from file properties, e-mail headers and mapped SharePoint columns ([ING-04.2](architecture/ingestion.md#ing-04-2), [ING-13.4](architecture/ingestion.md#ing-13-4)).
- <a id="f-04-2"></a>**F-04.2** Derive fields from path segments ([LAY-01](architecture/ingestion.md#lay-01)) and from regular expressions over the text ([LAY-02](architecture/ingestion.md#lay-02)).
- <a id="f-04-3"></a>**F-04.3** Store each value with its source and confidence and keep one effective value per field ([META-01](architecture/data-model.md#meta-01), [META-02](architecture/data-model.md#meta-02)).

<a id="f-05"></a>
### F-05 Embeddings

- <a id="f-05-1"></a>**F-05.1** Embed every chunk through an Azure AI Foundry embedding deployment, in batches that stay within its quota ([WF-04](architecture/ingestion.md#wf-04), [ING-08](architecture/ingestion.md#ing-08), [CMD-10](architecture/application.md#cmd-10), [ADP-20](architecture/overview.md#adp-20)).

<a id="f-06"></a>
### F-06 Ingestion control

- <a id="f-06-1"></a>**F-06.1** Resume after a crash without manual steps ([WF-01.3](architecture/ingestion.md#wf-01-3)).
- <a id="f-06-2"></a>**F-06.2** Pause and resume each stage ([CMD-03](architecture/application.md#cmd-03), [ING-11](architecture/ingestion.md#ing-11)).
- <a id="f-06-3"></a>**F-06.3** Retry failed files, one or all ([CMD-04](architecture/application.md#cmd-04), [ING-12](architecture/ingestion.md#ing-12)).
- <a id="f-06-4"></a>**F-06.4** Sample mode with a byte budget and a throughput report ([ING-10](architecture/ingestion.md#ing-10)).

<a id="f-07"></a>
### F-07 Ingestion tab

- <a id="f-07-1"></a>**F-07.1** Counts per status, throughput per hour and ETA per stage ([QRY-04](architecture/application.md#qry-04)).
- <a id="f-07-2"></a>**F-07.2** Failed-file list with path, stage, error, attempts and a Retry button ([CMD-04](architecture/application.md#cmd-04)).
- <a id="f-07-3"></a>**F-07.3** Pause and resume buttons per stage ([CMD-03](architecture/application.md#cmd-03)) and a sample-mode switch for the next scan ([CMD-02](architecture/application.md#cmd-02)).

<a id="f-08"></a>
### F-08 Search, read and browse

- <a id="f-08-1"></a>**F-08.1** Search in hybrid, full-text, fuzzy or vector mode, with filters for document type, client, date range and path prefix ([QRY-01](architecture/application.md#qry-01)).
- <a id="f-08-2"></a>**F-08.2** Search tab: text box, filters, mode switch, and results with snippet and metadata.
- <a id="f-08-3"></a>**F-08.3** Read a document's chunks by range ([QRY-02](architecture/application.md#qry-02)) and browse a source's tree ([QRY-03](architecture/application.md#qry-03)).

<a id="f-09"></a>
### F-09 Document view and annotation edits

- <a id="f-09-1"></a>**F-09.1** Show a document's extracted text, chunks and metadata, with every source's value for each field ([QRY-05](architecture/application.md#qry-05)).
- <a id="f-09-2"></a>**F-09.2** Edit a field by hand; manual values always win and are never overwritten ([CMD-05](architecture/application.md#cmd-05), [META-02](architecture/data-model.md#meta-02)).

<a id="f-10"></a>
### F-10 OCR path

**Retired**: OCR is out of scope; scanned PDFs are skipped ([SCOPE-03.7](README.md#scope-03-7)).

<a id="f-11"></a>
### F-11 LLM enrichment

**Retired**: no LLM for now ([SCOPE-04.4](README.md#scope-04-4)).

<a id="f-12"></a>
### F-12 Vector index build

- <a id="f-12-1"></a>**F-12.1** Build the HNSW index once after the bulk load, never during it ([CMD-07](architecture/application.md#cmd-07), [ING-09](architecture/ingestion.md#ing-09)).

<a id="f-13"></a>
### F-13 MCP server

- <a id="f-13-1"></a>**F-13.1** Read-only tools `search`, `read` and `list_path` over the same queries as the panel ([MCP-01](architecture/application.md#mcp-01), [MCP-02](architecture/application.md#mcp-02), [MCP-03](architecture/application.md#mcp-03), [MCP-04](architecture/application.md#mcp-04)).

<a id="f-14"></a>
### F-14 Chat tab

- <a id="f-14-1"></a>**F-14.1** Later, once an LLM is chosen: an LLM answers questions by calling the same tool functions as the MCP server, through the OpenAI SDK against an OpenAI-compatible endpoint, in a loop of about 5 tool-call turns, and the UI shows each tool call ([QRY-01](architecture/application.md#qry-01), [QRY-02](architecture/application.md#qry-02)).

<a id="f-15"></a>
### F-15 Authentication and role separation

- <a id="f-15-1"></a>**F-15.1** Basic auth on the panel and bearer tokens on MCP ([XC-01](architecture/overview.md#xc-01)).
- <a id="f-15-2"></a>**F-15.2** Read-only role for queries, write role for commands ([XC-02](architecture/overview.md#xc-02), [ARCH-03](architecture/overview.md#arch-03)).
- <a id="f-15-3"></a>**F-15.3** The VM's managed identity for Azure AI Foundry and Microsoft Graph ([XC-06](architecture/overview.md#xc-06)).

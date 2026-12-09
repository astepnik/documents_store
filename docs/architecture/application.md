# Application: commands, queries and MCP tools

The rules for commands and queries are in [ARCH-03](overview.md#arch-03). Every handler validates its input with Pydantic and uses parameterised SQL only ([RULE-03](../README.md#rule-03)).

## Commands

All commands run on the write role through [PORT-07](overview.md#port-07).

| ID | Command | Input | Effect | Called by |
|---|---|---|---|---|
| <a id="cmd-01"></a>CMD-01 | `RegisterSource` | `name`, `kind`, `uri`, `settings` | Inserts a source after a test listing through [PORT-01](overview.md#port-01). For SharePoint it first resolves the site URL and library name to `site_id` and `drive_id` ([ADP-19](overview.md#adp-19)). | CLI, Sources tab |
| <a id="cmd-02"></a>CMD-02 | `StartScan` | `source_id`, `sample_bytes` (optional) | Inserts a scan row and enqueues [WF-02](ingestion.md#wf-02). | CLI, Sources tab, Ingestion tab sample switch |
| <a id="cmd-03"></a>CMD-03 | `SetStagePaused` | `stage`, `paused` | Updates [TBL-06](data-model.md#tbl-06). | Ingestion tab |
| <a id="cmd-04"></a>CMD-04 | `RetryFiles` | `file_id`, or `all_failed` | Sets each failed file to `new` with `attempts = 0`, clears `error`, and enqueues [WF-03](ingestion.md#wf-03) with the next retry number ([WF-01.1](ingestion.md#wf-01-1)). | Ingestion tab |
| <a id="cmd-05"></a>CMD-05 | `EditAnnotation` | `doc_id`, `field`, `value` (null removes the manual entry) | Writes the `manual` entry and recomputes the columns ([META-02](data-model.md#meta-02)). | Document view |
| <a id="cmd-06"></a>CMD-06 | `StartEnrichment` | **Retired** | No LLM for now ([ADR-12](decisions.md#adr-12)). | |
| <a id="cmd-07"></a>CMD-07 | `BuildVectorIndex` | `force` (optional) | Builds the HNSW index of [TBL-05](data-model.md#tbl-05) if absent. Refuses while the embed queue has work, unless forced ([ING-09](ingestion.md#ing-09)). Runs as `docstore_owner`, because only the table owner can create an index ([XC-02.1](overview.md#xc-02-1)). | CLI |
| <a id="cmd-08"></a>CMD-08 | `RecordScanBatch` | `scan_id`, a page of file stats with hashes | Upserts files, classifies them ([ING-02](ingestion.md#ing-02)), updates scan counts, and returns the file IDs to queue. | [WF-02](ingestion.md#wf-02) |
| <a id="cmd-09"></a>CMD-09 | `ExtractFile` | `file_id` | Reads the content through the `fetch` method of [PORT-01](overview.md#port-01) (a SharePoint download, [ING-13.3](ingestion.md#ing-13-3)), then runs extraction, chunking and the path and regex layers in one transaction ([ING-04](ingestion.md#ing-04), [ING-06](ingestion.md#ing-06), [ING-07](ingestion.md#ing-07)); sets `extracted` or `skipped`. | [WF-03](ingestion.md#wf-03) |
| <a id="cmd-10"></a>CMD-10 | `EmbedChunks` | `file_id` | Embeds one batch of chunks without embeddings through [ADP-20](overview.md#adp-20) ([ING-08](ingestion.md#ing-08)); sets `done` when none remain. | [WF-04](ingestion.md#wf-04) |
| <a id="cmd-11"></a>CMD-11 | `OcrFile` | **Retired** | No OCR ([SCOPE-03.7](../README.md#scope-03-7)). | |
| <a id="cmd-12"></a>CMD-12 | `EnrichDocument` | **Retired** | No LLM for now ([ADR-12](decisions.md#adr-12)). | |
| <a id="cmd-13"></a>CMD-13 | `MarkFailed` | `file_id`, `stage`, `error` | Sets `failed` with the stage, error and attempt count. | Workflow failure path ([WF-01.2](ingestion.md#wf-01-2)) |

- <a id="cmd-09-1"></a>**CMD-09.1** If the file already has a document, for example after a content change, the command deletes it first. The cascade removes its chunks, so re-extraction never leaves duplicates.
- <a id="cmd-10-1"></a>**CMD-10.1** The command sends only chunks whose `emb` is null, so a repeated call after a crash re-sends at most one batch.

## Queries

All queries run on the read-only role through [PORT-08](overview.md#port-08). The panel, the MCP server and the later chat tab call the same functions.

<a id="qry-01"></a>
### QRY-01 search

```python
search(text: str | None = None,
       mode: Literal["hybrid", "fulltext", "fuzzy", "vector"] = "hybrid",
       doc_type: str | None = None, client: str | None = None,
       date_from: date | None = None, date_to: date | None = None,
       path_prefix: str | None = None, limit: int = 20) -> list[SearchHit]
```

- <a id="qry-01-1"></a>**QRY-01.1** Filters first. A `candidates` CTE joins documents to files with status `done`, then applies `doc_type` equality, `client` by trigram word similarity (`<%`) of at least `CLIENT_SIMILARITY`, so `Acme` matches `Acme Sp. z o.o.`, the `doc_date` range, and `path LIKE prefix || '%'`.
- <a id="qry-01-2"></a>**QRY-01.2** Full text: `tsv @@ websearch_to_tsquery('simple', :text)` over the candidates' chunks, ordered by `ts_rank_cd`, top `SEARCH_POOL` chunks.
- <a id="qry-01-3"></a>**QRY-01.3** Vector: the query text is embedded through [PORT-05](overview.md#port-05). The top `SEARCH_POOL` candidate chunks by `emb <=> :q` are taken, with `SET LOCAL hnsw.iterative_scan = relaxed_order` and `hnsw.ef_search = 100`, so filtered queries still return enough rows.
- <a id="qry-01-4"></a>**QRY-01.4** Fuzzy: candidates are ranked by the highest of `word_similarity(:text, chunks.text)`, `similarity(files.filename, :text)` and `similarity(documents.client, :text)`, using the trigram indexes.
- <a id="qry-01-5"></a>**QRY-01.5** Hybrid: each document takes the rank of its best chunk in the full-text list and in the vector list. Its score is the sum of 1 / (`RRF_K` + rank) over the lists it appears in.
- <a id="qry-01-6"></a>**QRY-01.6** Without `text`, only the filters apply and results are ordered by `doc_date` descending, nulls last; at least one filter is then required, so an empty call cannot list the whole archive. Modes `fulltext`, `fuzzy` and `vector` require `text`. Unknown arguments are rejected (the MCP SDK drops unknown keys, which the empty-call rule catches).
- <a id="qry-01-7"></a>**QRY-01.7** Output, one row per document: `doc_id`, `path`, `filename`, `title`, `doc_type`, `doc_date`, `client`, `owner`, `snippet`, `chunk_ord`, `page`, `score`, `fulltext_rank`, `vector_rank`. The snippet is `ts_headline` of the best full-text chunk, otherwise the first 300 characters of the best chunk.
- <a id="qry-01-8"></a>**QRY-01.8** `limit` is at most 100. Each mode is one parameterised statement.
- <a id="qry-01-9"></a>**QRY-01.9** If the embedding call fails, `hybrid` falls back to full text and marks the result `vector_unavailable`; `vector` returns an error. Search never waits on the embed queue: query embeddings bypass the queue limiter ([WF-01.6](ingestion.md#wf-01-6)).

<a id="qry-02"></a>
### QRY-02 read

- <a id="qry-02-1"></a>**QRY-02.1** `read(doc_id, chunk_from = 0, chunk_to = None)` returns the document's metadata columns and the chunks in the range, each with `ord`, `page` and `text`. At most 50 chunks per call.

<a id="qry-03"></a>
### QRY-03 list_path

- <a id="qry-03-1"></a>**QRY-03.1** `list_path(source_id, prefix = "")` returns the direct children of the prefix: folders with file counts, and files with status and `doc_id`. At most 500 entries, with a cursor for more.

<a id="qry-04"></a>
### QRY-04 ingestion_status

- <a id="qry-04-1"></a>**QRY-04.1** Counts of files per status, the paused stages, and the active scan.
- <a id="qry-04-2"></a>**QRY-04.2** Throughput for the last hour: files and MB extracted (`extracted_at`), files done (`done_at`), and chunks embedded. ETA per stage is the remaining work divided by the last hour's rate.
- <a id="qry-04-3"></a>**QRY-04.3** Failed files, paged: path, stage, error, attempts and `updated_at`. In-progress files show how long they have been in their status.

<a id="qry-05"></a>
### QRY-05 get_document

- <a id="qry-05-1"></a>**QRY-05.1** A document with its file record, the effective columns, every source's entry for each field ([META-01](data-model.md#meta-01)), and its chunks.

<a id="qry-06"></a>
### QRY-06 list_sources

- <a id="qry-06-1"></a>**QRY-06.1** Sources with the counts of their last scan.

## MCP tools

<a id="mcp-01"></a>
### MCP-01 Server

- <a id="mcp-01-1"></a>**MCP-01.1** `MCPServer` from the official `mcp` SDK 2.x (FastMCP was renamed), mounted at `/mcp` in the panel, Streamable HTTP, stateless, JSON responses ([ADR-03](decisions.md#adr-03)).
- <a id="mcp-01-2"></a>**MCP-01.2** Bearer-token authentication ([XC-01.2](overview.md#xc-01-2)). Every tool uses the read-only pool.
- <a id="mcp-01-3"></a>**MCP-01.3** Exactly the three tools below. None changes data, and none accepts SQL.
- <a id="mcp-01-4"></a>**MCP-01.4** Argument validation errors are returned as tool errors with a readable message. Limits are those of the queries.

| ID | Tool | Calls | Arguments |
|---|---|---|---|
| <a id="mcp-02"></a>MCP-02 | `search` | [QRY-01](#qry-01) | The same as `search`. The description lists the modes and filters. |
| <a id="mcp-03"></a>MCP-03 | `read` | [QRY-02](#qry-02) | `doc_id`, `chunk_from`, `chunk_to` |
| <a id="mcp-04"></a>MCP-04 | `list_path` | [QRY-03](#qry-03) | `source_id`, `prefix`, `cursor` |

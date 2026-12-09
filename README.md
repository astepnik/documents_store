# documents_store

Research and recommendation for an AI-friendly document store for a law firm
(100 GB+ of e-mail, SharePoint and file-share content, indexed by client,
handler and case type, searchable by humans and AI agents).

- **PoC design docs:** [`docs/README.md`](docs/README.md) is the entry point for the trimmed PoC: success criteria, features, plan, and a light hexagonal architecture. Every item has a stable, linkable ID. The earlier, larger design is in git history at commit `b3f3a95`.
- **Code (first version):** the `docstore` package. See [Running the PoC](#running-the-poc) below.
- **Report:** [`reports/Law firm AI document store options.md`](reports/Law%20firm%20AI%20document%20store%20options.md)
- **Research notes** (one file per track, with inline sources):
  `research_notes/Law firm AI document store options/`
  - `open_source_engines_and_dms.md` – search/vector engines and open-source DMSs
  - `open_source_ingestion_and_rag.md` – parsers, connectors, Onyx/RAGFlow and friends, local embedding models
  - `legal_vertical_saas.md` – Libra by Wolters Kluwer, NetDocuments, iManage, legal AI layers
  - `horizontal_saas_and_cloud.md` – Microsoft 365/Copilot, Azure AI Search, Glean, AWS, Google, M-Files
  - `build_your_own_architecture.md` – reference architecture, sizing, hardware, effort
  - `compliance_and_case_studies.md` – GDPR, professional secrecy (PL/DE/UK/EU), AI Act, firm case studies

## Running the PoC

The first version ingests Word (`.docx`), PDFs with a text layer and e-mail (`.eml`, `.msg`) from a
folder, embeds chunks with Azure AI Foundry, and serves hybrid search through a web panel and a
read-only MCP server. SharePoint is not built yet (docs: `STEP-11`). Language, layout and checks are
explained in `docs/architecture/decisions.md#adr-17`.

### On the Azure VM

1. Copy `.env.example` to `.env` and fill in the passwords, the Foundry endpoint and
   `EMBED_TPM_LIMIT`. Create the panel password hash with `docker compose run --rm panel hash-password`.
2. Start the stack. `migrate` runs first and is safe to repeat:

```bash
docker compose up -d --build
```

3. Register the archive folder (mounted read-only at `/data/archive` in the extract worker) and run a sample scan:

```bash
docker compose exec extract-worker docstore source add archive /data/archive
```

```bash
docker compose exec panel docstore scan 1 --sample-gb 3
```

4. Watch progress in the panel (`http://localhost:8000`, through an SSH tunnel or a TLS proxy), then
   print the throughput, token and cost report and share it before the full run:

```bash
docker compose exec panel docstore report --scan 1
```

5. After the full run is embedded, build the vector index:

```bash
docker compose exec panel docstore build-index
```

MCP clients connect to `http://<host>:8000/mcp/` with `Authorization: Bearer <token from MCP_TOKENS>`.

### Development checks

Install the tools and run every check:

```bash
uv sync
```

```bash
uv run ruff format --check docstore tests && uv run ruff check docstore tests && uv run mypy && uv run lint-imports
```

Unit tests need nothing else. Integration tests need a Postgres with the roles from
`deploy/initdb.sh` (passwords `owner`, `rw` and `ro` for tests):

```bash
docker run -d --name docstore-pg -p 55432:5432 -e POSTGRES_PASSWORD=postgres -e DOCSTORE_OWNER_PASSWORD=owner -e DOCSTORE_RW_PASSWORD=rw -e DOCSTORE_RO_PASSWORD=ro -v "$PWD/deploy/initdb.sh:/docker-entrypoint-initdb.d/initdb.sh:ro" pgvector/pgvector:pg17
```

```bash
DOCSTORE_TEST_DB=postgresql://postgres:postgres@localhost:55432/postgres uv run pytest
```

The tests use a fake embedder and make no Azure calls.

Extra checks, configured in `pyproject.toml`, `.yamllint` and `.hadolint.yaml`:

```bash
uvx codespell && uvx yamllint . && uvx --from shellcheck-py shellcheck deploy/*.sh && uvx --from hadolint-py hadolint Dockerfile
```

```bash
uv export --frozen --no-hashes --no-emit-project -q > /tmp/req.txt && uvx pip-audit --no-deps --disable-pip -r /tmp/req.txt
```

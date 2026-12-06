"""ADP-18: operator CLI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any

import psycopg
import typer

from docstore.adapters.wiring import Container
from docstore.application import commands, queries
from docstore.config import get_settings

app = typer.Typer(no_args_is_help=True, add_completion=False)
source_app = typer.Typer(no_args_is_help=True)
app.add_typer(source_app, name="source", help="Register and list sources.")


def _container() -> Container:
    return Container(get_settings())


def _print(data: Any) -> None:
    typer.echo(json.dumps(data, indent=2, default=str, ensure_ascii=False))


@app.command()
def migrate() -> None:
    """Apply new files from schema/ as the owner role (ADR-13)."""
    s = get_settings()
    if not s.database_url_owner:
        raise typer.BadParameter("DATABASE_URL_OWNER is not set")
    with psycopg.connect(s.database_url_owner, autocommit=True) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS schema_migrations (
                 version text PRIMARY KEY,
                 applied_at timestamptz NOT NULL DEFAULT now())"""
        )
        done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()}
        for path in sorted(Path(s.schema_dir).glob("*.sql")):
            if path.name in done:
                continue
            with conn.transaction():
                conn.execute(path.read_text(encoding="utf-8"))  # trusted file from the image
                conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.name,))
            typer.echo(f"applied {path.name}")
    typer.echo("schema up to date")


@source_app.command("add")
def source_add(
    name: str, uri: str, kind: Annotated[str, typer.Option(help="local or sharepoint")] = "local"
) -> None:
    """CMD-01: register a source after a test listing."""
    c = _container()
    path = str(Path(uri).resolve()) if kind == "local" else uri
    _print({"source_id": commands.register_source(c.write_store, c.sources, name, kind, path)})


@source_app.command("list")
def source_list() -> None:
    """QRY-06."""
    _print(queries.list_sources(_container().read_store))


@app.command()
def scan(
    source_id: int,
    sample_gb: Annotated[float | None, typer.Option(help="Sample budget in GB (ING-10)")] = None,
) -> None:
    """CMD-02: start a scan; workers do the rest."""
    c = _container()
    budget = int(sample_gb * 1024**3) if sample_gb else None
    _print({"scan_id": commands.start_scan(c.write_store, c.queue, source_id, budget)})


@app.command()
def status() -> None:
    """QRY-04: counts, throughput and failures."""
    c = _container()
    _print(
        {
            **queries.ingestion_status(c.read_store),
            "failed": queries.failed_files(c.read_store)[:10],
        }
    )


@app.command("build-index")
def build_index(force: bool = False) -> None:
    """CMD-07: build the HNSW index once the bulk load is embedded."""
    typer.echo(commands.build_vector_index(_container().write_store, force))


@app.command()
def report(scan_id: Annotated[int, typer.Option("--scan")]) -> None:
    """ING-10.3: sample throughput, tokens, cost and the 50 GB extrapolation."""
    s = get_settings()
    _print(
        queries.scan_report(
            _container().read_store, scan_id, s.embed_usd_per_million_tokens, s.embed_tpm_limit
        )
    )


@app.command()
def worker(
    queues: Annotated[str, typer.Option(help="Comma-separated: scan,extract,embed")],
) -> None:
    """Run DBOS workflows from the given queues."""
    from docstore.adapters.inbound.workflows import run_worker  # noqa: PLC0415

    run_worker(get_settings(), [q.strip() for q in queues.split(",") if q.strip()])


@app.command()
def panel(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Web panel, HTTP API and MCP at /mcp."""
    import uvicorn  # noqa: PLC0415

    from docstore.adapters.inbound.panel.app import create_app  # noqa: PLC0415

    uvicorn.run(create_app(get_settings()), host=host, port=port, log_level="info")


@app.command("hash-password")
def hash_password(password: Annotated[str, typer.Option(prompt=True, hide_input=True)]) -> None:
    """Print a bcrypt hash for PANEL_PASSWORD_HASH."""
    import bcrypt  # noqa: PLC0415

    typer.echo(bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode())

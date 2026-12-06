"""ADP-15: web panel (Ingestion, Search, document view) with MCP mounted at /mcp."""

import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated, Any

import anyio
import bcrypt
from fastapi import Depends, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import ValidationError

from docstore.adapters.inbound import mcp as mcp_adapter
from docstore.adapters.wiring import Container
from docstore.application import commands, queries
from docstore.application.queries import Mode, SearchArgs
from docstore.config import Settings
from docstore.ports.errors import PermanentError, TransientError

HERE = Path(__file__).parent
STAGES = commands.STAGES


def create_app(settings: Settings, container: Container | None = None) -> FastAPI:
    c = container or Container(settings)
    if not settings.panel_password_hash:
        raise ValueError("PANEL_PASSWORD_HASH is not set (docstore hash-password)")
    if not settings.mcp_token_list:
        raise ValueError("MCP_TOKENS is not set")
    server = mcp_adapter.build_server(c)
    mcp_app = mcp_adapter.asgi_app(server, settings.mcp_token_list)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with server.session_manager.run():
            yield

    app = FastAPI(title="docstore", lifespan=lifespan, docs_url=None, redoc_url=None)
    templates = Jinja2Templates(directory=HERE / "templates")
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    app.mount("/mcp", mcp_app)

    basic = HTTPBasic(realm="docstore")
    pw_hash = settings.panel_password_hash.encode()

    def user(creds: Annotated[HTTPBasicCredentials, Depends(basic)]) -> str:
        ok_user = secrets.compare_digest(creds.username.encode(), settings.panel_user.encode())
        ok_pw = bcrypt.checkpw(creds.password.encode(), pw_hash)
        if not (ok_user and ok_pw):
            raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Basic"})
        return creds.username

    Auth = Annotated[str, Depends(user)]  # noqa: N806  (a type alias local to the app)

    async def run(fn: Any, *args: Any) -> Any:
        return await anyio.to_thread.run_sync(fn, *args)

    # ---- Ingestion tab (F-06, F-07) ----
    @app.get("/", response_class=HTMLResponse)
    async def ingestion(request: Request, _: Auth) -> Response:
        sources = await run(queries.list_sources, c.read_store)
        return templates.TemplateResponse(
            request, "ingestion.html", {"sources": sources, "stages": STAGES, "tab": "ingestion"}
        )

    @app.get("/partials/status", response_class=HTMLResponse)
    async def status_partial(request: Request, _: Auth, page: int = 0) -> Response:
        status = await run(queries.ingestion_status, c.read_store)
        failed = await run(queries.failed_files, c.read_store, page)
        return templates.TemplateResponse(
            request, "_status.html", {"s": status, "failed": failed, "stages": STAGES, "page": page}
        )

    @app.post("/stages/{stage}/{action}")
    async def pause(stage: str, action: str, _: Auth) -> Response:
        if stage not in STAGES or action not in ("pause", "resume"):
            raise HTTPException(404)
        await run(commands.set_stage_paused, c.write_store, stage, action == "pause")
        return RedirectResponse("/", status_code=303)

    @app.post("/retry")
    async def retry(_: Auth, file_id: Annotated[int | None, Form()] = None) -> Response:
        await run(commands.retry_files, c.write_store, c.queue, file_id)
        return RedirectResponse("/", status_code=303)

    @app.post("/scan")
    async def scan(
        _: Auth,
        source_id: Annotated[int, Form()],
        sample_gb: Annotated[float | None, Form()] = None,
    ) -> Response:
        budget = int(sample_gb * 1024**3) if sample_gb else None
        await run(commands.start_scan, c.write_store, c.queue, source_id, budget)
        return RedirectResponse("/", status_code=303)

    # ---- Search tab (F-08) ----
    @app.get("/search", response_class=HTMLResponse)
    async def search_page(
        request: Request,
        _: Auth,
        text: str | None = None,
        mode: Mode = "hybrid",
        doc_type: str | None = None,
        client: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        path_prefix: str | None = None,
    ) -> Response:
        ctx: dict[str, Any] = {
            "tab": "search",
            "q": request.query_params,
            "result": None,
            "error": None,
        }
        if request.query_params:
            try:
                args = SearchArgs(
                    text=text,
                    mode=mode,
                    doc_type=doc_type or None,
                    client=client or None,
                    date_from=_date(date_from),
                    date_to=_date(date_to),
                    path_prefix=path_prefix or None,
                )
                ctx["result"] = await run(
                    queries.search, c.read_store, c.embedder, args, c.search_config
                )
            except (ValidationError, ValueError, TransientError, PermanentError) as exc:
                ctx["error"] = str(exc)
        name = "_results.html" if request.headers.get("hx-request") else "search.html"
        return templates.TemplateResponse(request, name, ctx)

    @app.get("/documents/{doc_id}", response_class=HTMLResponse)
    async def document(request: Request, doc_id: int, _: Auth) -> Response:
        try:
            doc = await run(queries.get_document, c.read_store, doc_id)
        except LookupError as exc:
            raise HTTPException(404) from exc
        return templates.TemplateResponse(request, "document.html", {"doc": doc, "tab": "search"})

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    return app


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None

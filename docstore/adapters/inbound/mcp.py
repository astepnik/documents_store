"""ADP-16: read-only MCP server with exactly three tools (MCP-01 to MCP-04)."""

from __future__ import annotations

import hmac
from collections.abc import Callable
from datetime import date
from typing import Any

import anyio
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import ValidationError
from starlette.types import ASGIApp, Receive, Scope, Send

from docstore.adapters.wiring import Container
from docstore.application import queries
from docstore.application.queries import Mode, SearchArgs
from docstore.ports.errors import PermanentError, TransientError

# MCP-01.4: failures the caller can act on go back to the client with their message.
# Anything else is a crash, and the SDK hides its details.
_EXPECTED = (ValidationError, ValueError, LookupError, TransientError, PermanentError)


async def _call(fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return await anyio.to_thread.run_sync(fn)
    except _EXPECTED as exc:
        raise ToolError(str(exc)) from exc


def build_server(c: Container) -> MCPServer[Any]:
    server: MCPServer[Any] = MCPServer(
        name="docstore",
        instructions=(
            "Search a law firm's document archive (Polish and English). Use `search` to "
            "find documents, `read` to read their chunks, and `list_path` to browse folders. "
            "All tools are read-only."
        ),
    )

    @server.tool(
        description=(
            "Search documents. Modes: hybrid (default; full text + embeddings), "
            "fulltext (exact words, numbers), fuzzy (misspellings, file names, client names), "
            "vector (meaning). Filters: doc_type (invoice, contract, letter, email, "
            "court_filing, memo, other), client (fuzzy match), date_from/date_to (YYYY-MM-DD), "
            "path_prefix. Without text, returns the newest documents matching the filters. "
            "limit 1-100."
        )
    )
    async def search(
        text: str | None = None,
        mode: Mode = "hybrid",
        doc_type: str | None = None,
        client: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        path_prefix: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        try:
            args = SearchArgs(
                text=text,
                mode=mode,
                doc_type=doc_type,
                client=client,
                date_from=date_from,
                date_to=date_to,
                path_prefix=path_prefix,
                limit=limit,
            )
        except ValidationError as exc:
            raise ToolError(str(exc)) from exc
        return await _call(lambda: queries.search(c.read_store, c.embedder, args, c.search_config))

    @server.tool(
        description="Read a document's metadata and chunks chunk_from..chunk_to (at most 50)."
    )
    async def read(doc_id: int, chunk_from: int = 0, chunk_to: int | None = None) -> dict[str, Any]:
        return await _call(lambda: queries.read(c.read_store, doc_id, chunk_from, chunk_to))

    @server.tool(
        description=(
            "List the folders and files directly under `prefix` in a source. "
            "Pass the returned cursor to get the next 500 entries."
        )
    )
    async def list_path(
        source_id: int, prefix: str = "", cursor: str | None = None
    ) -> dict[str, Any]:
        return await _call(lambda: queries.list_path(c.read_store, source_id, prefix, cursor))

    return server


class BearerAuth:
    """XC-01.2: constant-time comparison against MCP_TOKENS."""

    def __init__(self, app: ASGIApp, tokens: list[str]) -> None:
        self.app = app
        self.tokens = [t.encode() for t in tokens]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            header = dict(scope.get("headers") or []).get(b"authorization", b"")
            token = header[7:] if header.lower().startswith(b"bearer ") else b""
            ok = any(hmac.compare_digest(token, t) for t in self.tokens) if token else False
            if not ok:
                await send(
                    {
                        "type": "http.response.start",
                        "status": 401,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"www-authenticate", b"Bearer"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": b'{"error":"unauthorized"}'})
                return
        await self.app(scope, receive, send)


def asgi_app(server: MCPServer[Any], tokens: list[str]) -> ASGIApp:
    inner = server.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return BearerAuth(inner, tokens)

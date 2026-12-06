from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from docstore.adapters.wiring import load_rules
from docstore.domain.rules import RuleSet

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def rules() -> RuleSet:
    return load_rules(ROOT / "rules")


@pytest.fixture(scope="session")
def corpus(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from tests.corpus import build

    root = tmp_path_factory.mktemp("archive")
    build(root, salt="ingest")
    return root


@pytest.fixture(scope="session")
def admin_url() -> str:
    url = os.environ.get("DOCSTORE_TEST_DB")
    if not url:
        pytest.skip("DOCSTORE_TEST_DB is not set (admin URL of the compose Postgres)")
    return url


ROLE_PASSWORDS = {"docstore_owner": "owner", "docstore_rw": "rw", "docstore_ro": "ro"}


def _url(admin_url: str, role: str, db: str) -> str:
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(admin_url)
    host = parts.hostname or "localhost"
    netloc = f"{role}:{ROLE_PASSWORDS[role]}@{host}:{parts.port or 5432}"
    return urlunsplit((parts.scheme, netloc, f"/{db}", "", ""))


@pytest.fixture(scope="session")
def db_env(admin_url: str, tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, str]]:
    """Fresh `docstore_test` and `docstore_dbos_test` databases, migrated. Session-wide."""
    import psycopg
    from typer.testing import CliRunner

    from docstore.adapters.inbound.cli import app
    from docstore.config import get_settings

    with psycopg.connect(admin_url, autocommit=True) as conn:
        for name in ("docstore_test", "docstore_dbos_test"):
            conn.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        conn.execute("CREATE DATABASE docstore_test OWNER docstore_owner")
        conn.execute("CREATE DATABASE docstore_dbos_test OWNER docstore_rw")
    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(admin_url)
    with psycopg.connect(
        urlunsplit((*parts[:2], "/docstore_test", "", "")), autocommit=True
    ) as conn:
        conn.execute("CREATE EXTENSION vector")
        conn.execute("CREATE EXTENSION pg_trgm")
        conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")

    import bcrypt

    env = {
        "DATABASE_URL_OWNER": _url(admin_url, "docstore_owner", "docstore_test"),
        "DATABASE_URL_RW": _url(admin_url, "docstore_rw", "docstore_test"),
        "DATABASE_URL_RO": _url(admin_url, "docstore_ro", "docstore_test"),
        "DBOS_SYSTEM_DATABASE_URL": _url(admin_url, "docstore_rw", "docstore_dbos_test"),
        "EMBED_PROVIDER": "fake",
        "RULES_DIR": str(ROOT / "rules"),
        "SCHEMA_DIR": str(ROOT / "schema"),
        "PANEL_USER": "admin",
        "PANEL_PASSWORD_HASH": bcrypt.hashpw(b"secret", bcrypt.gensalt(4)).decode(),
        "MCP_TOKENS": "token-1,token-2",
        "QUEUE_CONCURRENCY_EXTRACT": "4",
        "QUEUE_CONCURRENCY_EMBED": "2",
        "EXECUTOR_ID": "pytest",
    }
    old = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    get_settings.cache_clear()
    result = CliRunner().invoke(app, ["migrate"])
    assert result.exit_code == 0, result.output
    again = CliRunner().invoke(app, ["migrate"])  # STEP-01.3: a second run changes nothing
    assert "applied" not in again.output, again.output
    yield env
    for k, v in old.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    get_settings.cache_clear()

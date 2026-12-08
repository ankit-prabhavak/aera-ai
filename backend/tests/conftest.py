"""Test fixtures. Tests run against a real PostgreSQL (with pgvector) database whose
schema is built by the Alembic migrations, so migrations are exercised too."""

import os
import secrets

# Must be set before any app module is imported (settings are read at import time).
os.environ["ENVIRONMENT"] = "test"
os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://aera:aera_dev_pw@localhost:5432/aera_test"
)
os.environ["JWT_SECRET_KEY"] = secrets.token_urlsafe(48)
os.environ["RATE_LIMIT_ENABLED"] = "true"  # limiter object exists; tests toggle .enabled

import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from app.core.database import engine  # noqa: E402
from app.core.rate_limiter import rate_limiter  # noqa: E402
from app.core.storage import LocalStorage, get_storage  # noqa: E402
from app.main import app  # noqa: E402
from tests.fakes import HashingEmbedder  # noqa: E402

TABLES = (
    "analysis_runs, briefings, workflow_executions, feedback, messages, conversations, model_usage, document_chunks, documents, audit_logs, refresh_tokens, workspace_members, workspaces, organization_members, organizations, users"
)


@pytest.fixture(scope="session", autouse=True)
def _migrated_schema():
    cfg = Config("alembic.ini")
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield


@pytest_asyncio.fixture(autouse=True)
async def _clean_db(_migrated_schema):
    rate_limiter.enabled = False  # most tests make many auth calls from one IP
    rate_limiter.backend = "postgres"
    async with engine.begin() as conn:
        await conn.execute(text("TRUNCATE rate_limit_counters"))
        await conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
def storage(tmp_path):
    """Local-disk storage in a per-test temp dir, injected in place of the configured backend."""
    store = LocalStorage(str(tmp_path / "objects"))
    app.dependency_overrides[get_storage] = lambda: store
    yield store
    app.dependency_overrides.pop(get_storage, None)


@pytest.fixture
def embedder():
    return HashingEmbedder()


@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


PASSWORD = "correct-horse-battery-9"


async def register(client: AsyncClient, email: str, org: str = "Acme Corp", name: str = "Test User") -> dict:
    resp = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": PASSWORD, "full_name": name, "organization_name": org},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def auth(tokens: dict) -> dict[str, str]:
    return {"Authorization": f"Bearer {tokens['access_token']}"}


@pytest_asyncio.fixture
async def alice(client):
    """A user who owns org 'Alpha' and its default workspace."""
    data = await register(client, "alice@alpha-corp.com", org="Alpha Inc", name="Alice")
    headers = auth(data["tokens"])
    ws = (await client.get("/api/v1/workspaces", headers=headers)).json()["items"][0]
    return {"data": data, "headers": headers, "workspace_id": ws["id"], "user_id": data["user"]["id"]}


@pytest_asyncio.fixture
async def bob(client):
    """A user in a different organization ('Beta'), used for tenant-isolation tests."""
    data = await register(client, "bob@beta-corp.com", org="Beta LLC", name="Bob")
    headers = auth(data["tokens"])
    ws = (await client.get("/api/v1/workspaces", headers=headers)).json()["items"][0]
    return {"data": data, "headers": headers, "workspace_id": ws["id"], "user_id": data["user"]["id"]}

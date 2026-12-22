import asyncio
import sys
import os
from typing import AsyncGenerator
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../apps/api"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../apps/worker"))

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.job import Job, JobRun, JobLog  # noqa: F401
from app.models.auth import User, APIKey  # noqa: F401

TEST_DATABASE_URL = "sqlite+aiosqlite:///:memory:"

# Matches INTERNAL_API_TOKEN in pyproject.toml / CI. The internal
# endpoints require this header, the same way the worker sends it.
INTERNAL_HEADERS = {
    "X-Internal-Token": "test-internal-token-not-for-production"
}


@pytest_asyncio.fixture(scope="session")
async def engine():
    _engine = create_async_engine(TEST_DATABASE_URL, echo=False)
    async with _engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield _engine
    await _engine.dispose()


@pytest_asyncio.fixture
async def db_session(engine) -> AsyncGenerator[AsyncSession, None]:
    TestSessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with TestSessionLocal() as session:
        yield session
        await session.rollback()


@pytest_asyncio.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with patch("app.services.job_service.enqueue_job", new_callable=AsyncMock) as mock_enqueue, \
         patch("app.services.job_service.get_existing_run_id", return_value=None), \
         patch("app.services.job_service.store_run_id", new_callable=AsyncMock):
        mock_enqueue.return_value = None
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers=INTERNAL_HEADERS,
        ) as ac:
            yield ac

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def auth_client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Client with a registered+logged-in user. Returns (client, token, user_id)."""
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db

    with patch("app.services.job_service.enqueue_job", new_callable=AsyncMock), \
         patch("app.services.job_service.get_existing_run_id", return_value=None), \
         patch("app.services.job_service.store_run_id", new_callable=AsyncMock):
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="http://test",
            headers=INTERNAL_HEADERS,
        ) as ac:
            # Register + login
            await ac.post("/v1/auth/register", json={
                "email": "test@flowforge.dev",
                "password": "testpass123",
                "full_name": "Test User",
            })
            login = await ac.post("/v1/auth/login", json={
                "email": "test@flowforge.dev",
                "password": "testpass123",
            })
            token = login.json()["access_token"]
            ac.headers.update({"Authorization": f"Bearer {token}"})
            yield ac

    app.dependency_overrides.clear()

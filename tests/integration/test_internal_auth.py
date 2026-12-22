import os
import sys
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../apps/api"))

from httpx import AsyncClient

from app.core.config import settings

# A run id that does not exist: with a valid internal token the guard
# passes and the handler answers 404, without one it answers 401/503.
MISSING_RUN = f"/internal/runs/{uuid.uuid4()}/started"
PAYLOAD = {"worker_id": "w1"}


class TestInternalTokenGuard:
    async def test_valid_token_passes_guard(self, client: AsyncClient):
        resp = await client.post(MISSING_RUN, json=PAYLOAD)
        assert resp.status_code == 404

    async def test_missing_token_rejected(self, client: AsyncClient):
        del client.headers["X-Internal-Token"]
        resp = await client.post(MISSING_RUN, json=PAYLOAD)
        assert resp.status_code == 401

    async def test_wrong_token_rejected(self, client: AsyncClient):
        resp = await client.post(
            MISSING_RUN,
            json=PAYLOAD,
            headers={"X-Internal-Token": "wrong-token"},
        )
        assert resp.status_code == 401

    async def test_unconfigured_token_fails_closed(
        self, client: AsyncClient, monkeypatch
    ):
        monkeypatch.setattr(settings, "INTERNAL_API_TOKEN", "")
        resp = await client.post(MISSING_RUN, json=PAYLOAD)
        assert resp.status_code == 503

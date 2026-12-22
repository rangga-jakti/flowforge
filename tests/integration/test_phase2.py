"""
Phase 2 tests:
- Retry engine (failed → new run queued, attempt increments)
- Dead-letter (exhausted retries → DEAD_LETTER)
- Timeout flow (TIMEOUT → retry → DLQ)
- Idempotency (duplicate run requests return same run)
- Retry policy math
"""

import sys
import os
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../apps/api"))

from app.core.retry import RetryPolicy


# ─── Retry policy unit tests ──────────────────────────────────────────────────

class TestRetryPolicy:
    def test_should_retry_within_limit(self):
        policy = RetryPolicy(max_retries=3)
        assert policy.should_retry(1) is True
        assert policy.should_retry(2) is True
        assert policy.should_retry(3) is True

    def test_should_not_retry_beyond_limit(self):
        policy = RetryPolicy(max_retries=3)
        assert policy.should_retry(4) is False
        assert policy.should_retry(5) is False

    def test_zero_retries(self):
        policy = RetryPolicy(max_retries=0)
        assert policy.should_retry(1) is False

    def test_backoff_increases_with_attempt(self):
        policy = RetryPolicy(max_retries=3, backoff_base=2.0, backoff_multiplier=2.0, jitter=0.0)
        b1 = policy.backoff_seconds(1)
        b2 = policy.backoff_seconds(2)
        b3 = policy.backoff_seconds(3)
        assert b1 == pytest.approx(2.0)
        assert b2 == pytest.approx(4.0)
        assert b3 == pytest.approx(8.0)

    def test_backoff_capped_at_max(self):
        policy = RetryPolicy(max_retries=10, backoff_base=2.0, backoff_multiplier=2.0,
                             jitter=0.0, max_backoff=10.0)
        assert policy.backoff_seconds(10) == pytest.approx(10.0)

    def test_backoff_has_jitter(self):
        policy = RetryPolicy(max_retries=3, backoff_base=10.0, jitter=0.2)
        values = {policy.backoff_seconds(1) for _ in range(20)}
        # With jitter, we should see variation
        assert len(values) > 1


# ─── Retry integration tests (API) ───────────────────────────────────────────

class TestRetryFlow:
    async def test_failed_job_gets_retried(self, auth_client: AsyncClient):
        client = auth_client
        """When a run fails and max_retries > 0, a new run is created."""
        enqueue_calls = []

        async def capture_enqueue(**kwargs):
            enqueue_calls.append(kwargs)

        with patch("app.services.job_service.enqueue_job", side_effect=capture_enqueue):
            create_resp = await client.post("/v1/jobs", json={
                "name": "Retry Test",
                "handler": "flowforge.demo.fail",
                "max_retries": 2,
            })
            job_id = create_resp.json()["id"]

            run_resp = await client.post(f"/v1/jobs/{job_id}/run", json={})
            run_id = run_resp.json()["id"]

            await client.post(f"/internal/runs/{run_id}/started", json={"worker_id": "w1"})

            # Fail attempt 1
            fail_resp = await client.post(f"/internal/runs/{run_id}/failed", json={
                "error_message": "boom",
                "error_type": "RuntimeError",
            })
            assert fail_resp.status_code == 200

        # Should have enqueued twice: original + retry
        assert len(enqueue_calls) == 2
        assert enqueue_calls[1]["attempt"] == 2
        assert enqueue_calls[1]["delay_seconds"] > 0  # backoff applied

        # Original run is FAILED
        run_data = (await client.get(f"/v1/jobs/runs/{run_id}")).json()
        assert run_data["status"] == "FAILED"

        # Job has a new QUEUED run
        runs_data = (await client.get(f"/v1/jobs/{job_id}/runs")).json()
        assert runs_data["total"] == 2
        statuses = {r["status"] for r in runs_data["items"]}
        assert "QUEUED" in statuses

    async def test_exhausted_retries_moves_to_dead_letter(self, auth_client: AsyncClient):
        client = auth_client
        """After max_retries attempts, job status becomes DEAD_LETTER."""
        with patch("app.services.job_service.enqueue_job", new_callable=AsyncMock):
            create_resp = await client.post("/v1/jobs", json={
                "name": "DLQ Test",
                "handler": "flowforge.demo.fail",
                "max_retries": 1,
            })
            job_id = create_resp.json()["id"]

            run_resp = await client.post(f"/v1/jobs/{job_id}/run", json={})
            run_id = run_resp.json()["id"]

            await client.post(f"/internal/runs/{run_id}/started", json={"worker_id": "w1"})

            # Fail attempt 1 - should create attempt 2
            await client.post(f"/internal/runs/{run_id}/failed", json={
                "error_message": "fail1", "error_type": "Error",
            })

            # Get the retry run
            runs = (await client.get(f"/v1/jobs/{job_id}/runs")).json()
            retry_run = next(r for r in runs["items"] if r["id"] != run_id)
            retry_run_id = retry_run["id"]

            await client.post(f"/internal/runs/{retry_run_id}/started", json={"worker_id": "w1"})

            # Fail attempt 2 - max_retries=1 means only 1 retry → now DLQ
            await client.post(f"/internal/runs/{retry_run_id}/failed", json={
                "error_message": "fail2", "error_type": "Error",
            })

        job = (await client.get(f"/v1/jobs/{job_id}")).json()
        assert job["status"] == "DEAD_LETTER"

    async def test_no_retry_when_max_retries_zero(self, auth_client: AsyncClient):
        client = auth_client
        """max_retries=0 means go straight to DEAD_LETTER on first failure."""
        enqueue_calls = []

        async def capture(**kwargs):
            enqueue_calls.append(kwargs)

        with patch("app.services.job_service.enqueue_job", side_effect=capture):
            create_resp = await client.post("/v1/jobs", json={
                "name": "No Retry",
                "handler": "flowforge.demo.fail",
                "max_retries": 0,
            })
            job_id = create_resp.json()["id"]
            run_resp = await client.post(f"/v1/jobs/{job_id}/run", json={})
            run_id = run_resp.json()["id"]
            await client.post(f"/internal/runs/{run_id}/started", json={"worker_id": "w1"})
            await client.post(f"/internal/runs/{run_id}/failed", json={
                "error_message": "no retry", "error_type": "Error",
            })

        # Only 1 enqueue call (the original), no retry
        assert len(enqueue_calls) == 1
        job = (await client.get(f"/v1/jobs/{job_id}")).json()
        assert job["status"] == "DEAD_LETTER"


class TestTimeoutFlow:
    async def test_timeout_triggers_retry(self, auth_client: AsyncClient):
        client = auth_client
        """Timeout follows the same retry path as failure."""
        enqueue_calls = []

        async def capture(**kwargs):
            enqueue_calls.append(kwargs)

        with patch("app.services.job_service.enqueue_job", side_effect=capture):
            create_resp = await client.post("/v1/jobs", json={
                "name": "Timeout Retry",
                "handler": "flowforge.demo.slow",
                "max_retries": 2,
                "timeout_seconds": 1,
            })
            job_id = create_resp.json()["id"]
            run_resp = await client.post(f"/v1/jobs/{job_id}/run", json={})
            run_id = run_resp.json()["id"]
            await client.post(f"/internal/runs/{run_id}/started", json={"worker_id": "w1"})

            timeout_resp = await client.post(f"/internal/runs/{run_id}/timeout")
            assert timeout_resp.status_code == 200

        run = (await client.get(f"/v1/jobs/runs/{run_id}")).json()
        assert run["status"] == "TIMEOUT"
        # Should have scheduled a retry
        assert len(enqueue_calls) == 2
        assert enqueue_calls[1]["attempt"] == 2


class TestIdempotency:
    async def test_duplicate_run_returns_same_run(self, auth_client: AsyncClient):
        client = auth_client
        """Two requests with same idempotency key return the same run."""
        enqueue_calls = []

        async def capture(**kwargs):
            enqueue_calls.append(kwargs)

        # Need a real Redis for idempotency. Mock it out:
        existing_run_ids: dict[str, str] = {}

        async def mock_get_existing(job_id: str, key: str) -> str | None:
            return existing_run_ids.get(f"{job_id}:{key}")

        async def mock_store(job_id: str, key: str, run_id: str) -> None:
            existing_run_ids[f"{job_id}:{key}"] = run_id

        with patch("app.services.job_service.enqueue_job", side_effect=capture), \
             patch("app.services.job_service.get_existing_run_id", side_effect=mock_get_existing), \
             patch("app.services.job_service.store_run_id", side_effect=mock_store):

            create_resp = await client.post("/v1/jobs", json={
                "name": "Idempotency Test",
                "handler": "flowforge.demo.echo",
            })
            job_id = create_resp.json()["id"]

            # First request
            run1_resp = await client.post(f"/v1/jobs/{job_id}/run", json={
                "idempotency_key": "unique-key-abc",
                "payload": {"data": "first"},
            })
            assert run1_resp.status_code == 202
            run1_id = run1_resp.json()["id"]

            # Second request with same key
            run2_resp = await client.post(f"/v1/jobs/{job_id}/run", json={
                "idempotency_key": "unique-key-abc",
                "payload": {"data": "second"},  # different payload - should be ignored
            })
            assert run2_resp.status_code == 202
            run2_id = run2_resp.json()["id"]

        # Both return the same run
        assert run1_id == run2_id
        # Enqueue called only once
        assert len(enqueue_calls) == 1

    async def test_different_keys_create_different_runs(self, auth_client: AsyncClient):
        client = auth_client
        """Different idempotency keys create separate runs."""
        with patch("app.services.job_service.enqueue_job", new_callable=AsyncMock), \
             patch("app.services.job_service.get_existing_run_id", return_value=None), \
             patch("app.services.job_service.store_run_id", new_callable=AsyncMock):

            create_resp = await client.post("/v1/jobs", json={
                "name": "Different Keys",
                "handler": "flowforge.demo.echo",
            })
            job_id = create_resp.json()["id"]

            run1 = (await client.post(f"/v1/jobs/{job_id}/run", json={
                "idempotency_key": "key-A"
            })).json()

            run2 = (await client.post(f"/v1/jobs/{job_id}/run", json={
                "idempotency_key": "key-B"
            })).json()

        assert run1["id"] != run2["id"]

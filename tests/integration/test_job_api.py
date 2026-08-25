import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../apps/api"))

import pytest
from httpx import AsyncClient


class TestJobCRUD:
    async def test_create_job(self, auth_client: AsyncClient):
        resp = await auth_client.post("/v1/jobs", json={
            "name": "Test Job", "handler": "flowforge.demo.echo",
            "description": "A test job", "timeout_seconds": 60, "max_retries": 3,
        })
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Test Job"
        assert data["status"] == "CREATED"

    async def test_get_job(self, auth_client: AsyncClient):
        create_resp = await auth_client.post("/v1/jobs", json={
            "name": "Get Test", "handler": "flowforge.demo.add",
        })
        job_id = create_resp.json()["id"]
        resp = await auth_client.get(f"/v1/jobs/{job_id}")
        assert resp.status_code == 200
        assert resp.json()["id"] == job_id

    async def test_get_nonexistent_job(self, auth_client: AsyncClient):
        resp = await auth_client.get("/v1/jobs/00000000-0000-0000-0000-000000000000")
        assert resp.status_code == 404

    async def test_list_jobs(self, auth_client: AsyncClient):
        for i in range(3):
            await auth_client.post("/v1/jobs", json={
                "name": f"List {i}", "handler": "flowforge.demo.echo"
            })
        resp = await auth_client.get("/v1/jobs")
        assert resp.status_code == 200
        assert resp.json()["total"] >= 3

    async def test_update_job(self, auth_client: AsyncClient):
        create_resp = await auth_client.post("/v1/jobs", json={
            "name": "Original", "handler": "flowforge.demo.echo"
        })
        job_id = create_resp.json()["id"]
        resp = await auth_client.patch(f"/v1/jobs/{job_id}", json={"name": "Updated"})
        assert resp.status_code == 200
        assert resp.json()["name"] == "Updated"

    async def test_delete_job(self, auth_client: AsyncClient):
        create_resp = await auth_client.post("/v1/jobs", json={
            "name": "Delete Me", "handler": "flowforge.demo.echo"
        })
        job_id = create_resp.json()["id"]
        assert (await auth_client.delete(f"/v1/jobs/{job_id}")).status_code == 204
        assert (await auth_client.get(f"/v1/jobs/{job_id}")).status_code == 404


class TestJobRun:
    async def test_run_job(self, auth_client: AsyncClient):
        create_resp = await auth_client.post("/v1/jobs", json={
            "name": "Run Test", "handler": "flowforge.demo.echo"
        })
        job_id = create_resp.json()["id"]
        resp = await auth_client.post(f"/v1/jobs/{job_id}/run", json={"payload": {"x": 1}})
        assert resp.status_code == 202
        assert resp.json()["status"] == "QUEUED"

    async def test_run_with_default_payload_merge(self, auth_client: AsyncClient):
        create_resp = await auth_client.post("/v1/jobs", json={
            "name": "Merge", "handler": "flowforge.demo.add", "default_payload": {"a": 10}
        })
        job_id = create_resp.json()["id"]
        resp = await auth_client.post(f"/v1/jobs/{job_id}/run", json={"payload": {"b": 5}})
        assert resp.status_code == 202
        assert resp.json()["payload"] == {"a": 10, "b": 5}

    async def test_list_runs(self, auth_client: AsyncClient):
        create_resp = await auth_client.post("/v1/jobs", json={
            "name": "Multi Run", "handler": "flowforge.demo.echo"
        })
        job_id = create_resp.json()["id"]
        await auth_client.post(f"/v1/jobs/{job_id}/run", json={})
        await auth_client.post(f"/v1/jobs/{job_id}/run", json={})
        resp = await auth_client.get(f"/v1/jobs/{job_id}/runs")
        assert resp.json()["total"] == 2


class TestWorkerCallbacks:
    async def test_full_success_lifecycle(self, auth_client: AsyncClient):
        create_resp = await auth_client.post("/v1/jobs", json={
            "name": "Lifecycle", "handler": "flowforge.demo.echo"
        })
        job_id = create_resp.json()["id"]
        run_resp = await auth_client.post(f"/v1/jobs/{job_id}/run", json={})
        run_id = run_resp.json()["id"]

        assert (await auth_client.post(f"/internal/runs/{run_id}/started",
            json={"worker_id": "w1"})).status_code == 200
        assert (await auth_client.get(f"/v1/jobs/runs/{run_id}")).json()["status"] == "RUNNING"
        assert (await auth_client.post(f"/internal/runs/{run_id}/logs",
            json={"level": "INFO", "message": "doing work"})).status_code == 201
        assert (await auth_client.post(f"/internal/runs/{run_id}/success",
            json={"result": {"out": "done"}})).status_code == 200

        final = (await auth_client.get(f"/v1/jobs/runs/{run_id}")).json()
        assert final["status"] == "SUCCESS"
        assert final["result"] == {"out": "done"}

        logs = (await auth_client.get(f"/v1/jobs/runs/{run_id}/logs")).json()
        assert any(l["message"] == "doing work" for l in logs)

    async def test_full_failure_lifecycle(self, auth_client: AsyncClient):
        create_resp = await auth_client.post("/v1/jobs", json={
            "name": "Fail Test", "handler": "flowforge.demo.fail", "max_retries": 0
        })
        job_id = create_resp.json()["id"]
        run_resp = await auth_client.post(f"/v1/jobs/{job_id}/run", json={})
        run_id = run_resp.json()["id"]
        await auth_client.post(f"/internal/runs/{run_id}/started", json={"worker_id": "w1"})
        await auth_client.post(f"/internal/runs/{run_id}/failed",
            json={"error_message": "broke", "error_type": "RuntimeError"})
        final = (await auth_client.get(f"/v1/jobs/runs/{run_id}")).json()
        assert final["status"] == "FAILED"
        assert final["error_message"] == "broke"

    async def test_invalid_transition_rejected(self, auth_client: AsyncClient):
        create_resp = await auth_client.post("/v1/jobs", json={
            "name": "Trans Test", "handler": "flowforge.demo.echo"
        })
        job_id = create_resp.json()["id"]
        run_resp = await auth_client.post(f"/v1/jobs/{job_id}/run", json={})
        run_id = run_resp.json()["id"]
        resp = await auth_client.post(f"/internal/runs/{run_id}/success", json={"result": None})
        assert resp.status_code == 409


class TestHealth:
    async def test_health(self, auth_client: AsyncClient):
        resp = await auth_client.get("/health")
        assert resp.status_code == 200

"""
Stale run recovery.

Background task that runs in every worker process.
Detects JobRuns that are stuck in RUNNING state because their worker died.

Detection criteria:
  - JobRun.status == RUNNING
  - JobRun.started_at < now() - WORKER_HEARTBEAT_TTL
  - Worker is not alive in Redis (heartbeat expired)

Action: POST /internal/runs/{id}/failed { error_type: "WorkerLost" }
The API's job_service will then apply the retry policy.

Poll interval: every RECOVERY_POLL_INTERVAL seconds.
"""

import asyncio
from datetime import datetime, timedelta, timezone

import httpx

from worker.config import internal_headers, settings
from worker.logging import get_logger

logger = get_logger(__name__)

RECOVERY_POLL_INTERVAL = 15  # seconds


class StaleRunRecovery:
    def __init__(self, worker_id: str) -> None:
        self.worker_id = worker_id
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=settings.API_BASE_URL,
                timeout=10.0,
                headers=internal_headers(),
            )
        return self._client

    async def run_loop(self, running_flag: "list[bool]") -> None:
        """running_flag is a 1-element list used as a mutable bool from the caller."""
        await asyncio.sleep(RECOVERY_POLL_INTERVAL)  # initial delay
        while running_flag[0]:
            try:
                await self._recover_stale_runs()
            except Exception as e:
                logger.warning("recovery_loop_error", error=str(e))
            await asyncio.sleep(RECOVERY_POLL_INTERVAL)

    async def _recover_stale_runs(self) -> None:
        client = await self._get_client()

        # 1. Fetch stale RUNNING runs from the API
        cutoff = datetime.now(timezone.utc) - timedelta(
            seconds=settings.WORKER_HEARTBEAT_TTL + 5
        )
        try:
            resp = await client.get(
                "/internal/runs/stale",
                params={"started_before": cutoff.isoformat()},
            )
            if resp.status_code == 404:
                # Endpoint not yet available (shouldn't happen)
                return
            resp.raise_for_status()
            stale_runs = resp.json().get("runs", [])
        except Exception as e:
            logger.warning("recovery_fetch_stale_failed", error=str(e))
            return

        if not stale_runs:
            return

        # 2. Check which workers are still alive
        try:
            workers_resp = await client.get("/internal/workers")
            workers_resp.raise_for_status()
            alive_workers = {
                w["worker_id"]
                for w in workers_resp.json().get("workers", [])
            }
        except Exception as e:
            logger.warning("recovery_fetch_workers_failed", error=str(e))
            return

        # 3. For each stale run whose worker is dead → mark failed
        recovered = 0
        for run in stale_runs:
            run_id = run["id"]
            run_worker = run.get("worker_id")

            if run_worker and run_worker in alive_workers:
                continue  # worker still alive, just slow

            logger.warning(
                "stale_run_detected",
                run_id=run_id,
                worker_id=run_worker,
                recovery_worker=self.worker_id,
            )
            try:
                await client.post(
                    f"/internal/runs/{run_id}/failed",
                    json={
                        "error_message": f"Worker '{run_worker}' lost (heartbeat expired)",
                        "error_type": "WorkerLost",
                    },
                )
                recovered += 1
            except Exception as e:
                logger.warning("recovery_mark_failed_error", run_id=run_id, error=str(e))

        if recovered:
            logger.info("stale_runs_recovered", count=recovered)

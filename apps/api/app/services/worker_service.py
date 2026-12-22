"""
Worker registry - Redis-backed heartbeat store.

Each worker sends:
    POST /internal/workers/heartbeat
    { worker_id, status, current_run_id }

We store in Redis as a hash with TTL = WORKER_HEARTBEAT_TTL.
If TTL expires → worker is considered dead.

Key: flowforge:workers:{worker_id}
TTL: 30 seconds (configurable)

Stale worker recovery (Phase 2):
    A background task scans for RUNNING job_runs where worker TTL has expired.
    Those runs are re-queued. Implemented in worker/recovery.py.
"""

import json
import time
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger
from app.queue.client import get_redis

logger = get_logger(__name__)

WORKER_KEY_PREFIX = "flowforge:workers"


class WorkerService:
    async def record_heartbeat(
        self,
        worker_id: str,
        status: str = "idle",
        current_run_id: str | None = None,
    ) -> None:
        redis = await get_redis()
        key = f"{WORKER_KEY_PREFIX}:{worker_id}"
        data = {
            "worker_id": worker_id,
            "status": status,
            "current_run_id": current_run_id or "",
            "last_seen": time.time(),
        }
        await redis.set(key, json.dumps(data), ex=settings.WORKER_HEARTBEAT_TTL)

    async def list_workers(self) -> list[dict[str, Any]]:
        redis = await get_redis()
        keys = await redis.keys(f"{WORKER_KEY_PREFIX}:*")
        workers = []
        for key in keys:
            raw = await redis.get(key)
            if raw:
                try:
                    w = json.loads(raw)
                    workers.append(w)
                except json.JSONDecodeError:
                    pass
        return workers

    async def get_worker(self, worker_id: str) -> dict[str, Any] | None:
        redis = await get_redis()
        key = f"{WORKER_KEY_PREFIX}:{worker_id}"
        raw = await redis.get(key)
        if raw:
            return json.loads(raw)
        return None

    async def is_worker_alive(self, worker_id: str) -> bool:
        return await self.get_worker(worker_id) is not None

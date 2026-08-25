"""
Idempotency store.

When a client sends:
    POST /v1/jobs/{id}/run
    Idempotency-Key: abc123

We store the run_id against that key in Redis for TTL seconds.
If the same key arrives again within TTL, return the existing run_id instead
of creating a new JobRun.

Key format: flowforge:idempotency:{job_id}:{key}
TTL:        24h by default
"""

from app.core.logging import get_logger
from app.queue.client import get_redis

logger = get_logger(__name__)

IDEMPOTENCY_TTL = 86400  # 24 hours
KEY_PREFIX = "flowforge:idempotency"


def _redis_key(job_id: str, idempotency_key: str) -> str:
    return f"{KEY_PREFIX}:{job_id}:{idempotency_key}"


async def get_existing_run_id(job_id: str, idempotency_key: str) -> str | None:
    redis = await get_redis()
    key = _redis_key(job_id, idempotency_key)
    value = await redis.get(key)
    if value:
        logger.info("idempotency_hit", job_id=job_id, idempotency_key=idempotency_key)
    return value


async def store_run_id(job_id: str, idempotency_key: str, run_id: str) -> None:
    redis = await get_redis()
    key = _redis_key(job_id, idempotency_key)
    await redis.set(key, run_id, ex=IDEMPOTENCY_TTL)
    logger.info(
        "idempotency_stored",
        job_id=job_id,
        idempotency_key=idempotency_key,
        run_id=run_id,
    )

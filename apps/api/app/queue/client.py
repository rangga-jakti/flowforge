"""
Redis-backed job queue.

Two queues:
  1. Immediate: flowforge:jobs         - LPUSH/BRPOP list
  2. Delayed:   flowforge:jobs:delayed - Sorted set (score = Unix timestamp to process at)

Workers pull from the immediate queue.
A lightweight scheduler loop promotes delayed jobs to the immediate queue when due.
This gives us retry backoff without an external scheduler dependency.
"""

import json
import time
from typing import Any

import redis.asyncio as aioredis

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

DELAYED_QUEUE = f"{settings.QUEUE_NAME}:delayed"

_redis_pool: aioredis.Redis | None = None


async def get_redis() -> aioredis.Redis:
    global _redis_pool
    if _redis_pool is None:
        _redis_pool = aioredis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis_pool


async def enqueue_job(
    job_id: str,
    run_id: str,
    handler: str,
    payload: dict[str, Any] | None,
    timeout_seconds: int,
    attempt: int = 1,
    delay_seconds: float = 0.0,
) -> None:
    redis = await get_redis()
    message = json.dumps(
        {
            "job_id": job_id,
            "run_id": run_id,
            "handler": handler,
            "payload": payload or {},
            "timeout_seconds": timeout_seconds,
            "attempt": attempt,
        }
    )

    if delay_seconds > 0:
        score = time.time() + delay_seconds
        await redis.zadd(DELAYED_QUEUE, {message: score})
        logger.info(
            "job_enqueued_delayed",
            job_id=job_id,
            run_id=run_id,
            delay_seconds=round(delay_seconds, 2),
        )
    else:
        await redis.lpush(settings.QUEUE_NAME, message)
        logger.info(
            "job_enqueued",
            job_id=job_id,
            run_id=run_id,
            handler=handler,
            queue=settings.QUEUE_NAME,
        )


async def promote_delayed_jobs() -> int:
    """
    Move due delayed jobs to the immediate queue.
    Called by the worker's background loop every second.
    Returns number of jobs promoted.
    """
    redis = await get_redis()
    now = time.time()

    # Get all jobs due now (score <= now)
    due: list[str] = await redis.zrangebyscore(DELAYED_QUEUE, "-inf", now)
    if not due:
        return 0

    pipe = redis.pipeline()
    for message in due:
        pipe.lpush(settings.QUEUE_NAME, message)
        pipe.zrem(DELAYED_QUEUE, message)
    await pipe.execute()

    logger.info("delayed_jobs_promoted", count=len(due))
    return len(due)


async def close_redis() -> None:
    global _redis_pool
    if _redis_pool is not None:
        await _redis_pool.aclose()
        _redis_pool = None

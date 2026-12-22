"""
Metrics endpoints.

GET /metrics        - Prometheus text format (scraped by Prometheus server)
GET /v1/metrics     - Human-readable JSON summary for dashboard
"""

import json
import time

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse, JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import func, select, text

from app.core.metrics import (
    queue_depth,
    queue_delayed_depth,
    workers_active,
    workers_busy,
)
from app.core.logging import get_logger
from app.db.session import AsyncSessionLocal

logger = get_logger(__name__)
router = APIRouter(tags=["observability"])


@router.get("/metrics", response_class=PlainTextResponse)
async def prometheus_metrics() -> PlainTextResponse:
    """Prometheus scrape endpoint - returns metrics in text exposition format."""
    await _refresh_gauges()
    data = generate_latest()
    return PlainTextResponse(content=data.decode("utf-8"), media_type=CONTENT_TYPE_LATEST)


@router.get("/v1/metrics")
async def metrics_summary() -> JSONResponse:
    """Human-readable metrics summary for the dashboard."""
    from app.models.job import Job, JobRun, JobStatus
    from app.services.worker_service import WorkerService

    await _refresh_gauges()

    async with AsyncSessionLocal() as db:
        # Job counts by status
        status_counts_raw = await db.execute(
            select(Job.status, func.count(Job.id))
            .where(Job.deleted_at.is_(None))
            .group_by(Job.status)
        )
        status_counts = {row[0]: row[1] for row in status_counts_raw}

        # Run counts by status
        run_counts_raw = await db.execute(
            select(JobRun.status, func.count(JobRun.id)).group_by(JobRun.status)
        )
        run_counts = {row[0]: row[1] for row in run_counts_raw}

        # Recent run stats (last 24h)
        recent_runs = await db.execute(
            text("""
                SELECT
                    COUNT(*) FILTER (WHERE status = 'SUCCESS') as success,
                    COUNT(*) FILTER (WHERE status = 'FAILED') as failed,
                    COUNT(*) FILTER (WHERE status = 'TIMEOUT') as timeout,
                    AVG(EXTRACT(EPOCH FROM (finished_at - started_at)) * 1000)
                        FILTER (WHERE status = 'SUCCESS' AND finished_at IS NOT NULL) as avg_duration_ms
                FROM job_runs
                WHERE created_at > NOW() - INTERVAL '24 hours'
            """)
        )
        recent = recent_runs.mappings().one()

        # Total runs for success rate
        total_recent = (recent["success"] or 0) + (recent["failed"] or 0) + (recent["timeout"] or 0)
        success_rate = (
            round((recent["success"] or 0) / total_recent * 100, 2)
            if total_recent > 0 else 100.0
        )

    # Workers
    worker_service = WorkerService()
    workers = await worker_service.list_workers()
    alive = len(workers)
    busy = sum(1 for w in workers if w.get("status") == "busy")

    return JSONResponse({
        "timestamp": time.time(),
        "jobs": {
            "by_status": status_counts,
        },
        "runs": {
            "by_status": run_counts,
        },
        "last_24h": {
            "success": recent["success"] or 0,
            "failed": recent["failed"] or 0,
            "timeout": recent["timeout"] or 0,
            "success_rate_pct": success_rate,
            "avg_duration_ms": round(recent["avg_duration_ms"] or 0, 2),
        },
        "queue": {
            "immediate_depth": int(queue_depth._value.get()),
            "delayed_depth": int(queue_delayed_depth._value.get()),
        },
        "workers": {
            "active": alive,
            "busy": busy,
            "idle": alive - busy,
            "details": workers,
        },
    })


async def _refresh_gauges() -> None:
    """Update gauge metrics from live data sources."""
    try:
        from app.queue.client import get_redis
        from app.core.config import settings

        redis = await get_redis()
        depth = await redis.llen(settings.QUEUE_NAME)
        delayed = await redis.zcard(f"{settings.QUEUE_NAME}:delayed")
        queue_depth.set(depth)
        queue_delayed_depth.set(delayed)
    except Exception as e:
        logger.warning("metrics_queue_refresh_failed", error=str(e))

    try:
        from app.services.worker_service import WorkerService
        ws = WorkerService()
        all_workers = await ws.list_workers()
        workers_active.set(len(all_workers))
        workers_busy.set(sum(1 for w in all_workers if w.get("status") == "busy"))
    except Exception as e:
        logger.warning("metrics_worker_refresh_failed", error=str(e))

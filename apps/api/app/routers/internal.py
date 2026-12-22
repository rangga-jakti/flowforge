"""
Internal API, called by workers only.

Every route requires the shared INTERNAL_API_TOKEN in the
X-Internal-Token header (see app.core.deps.require_internal_token).
"""

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import require_internal_token
from app.core.logging import get_logger
from app.db.session import get_db
from app.services.job_service import (
    InvalidJobTransitionError,
    JobRunNotFoundError,
    JobService,
)
from app.services.worker_service import WorkerService

logger = get_logger(__name__)
router = APIRouter(
    prefix="/internal",
    tags=["internal"],
    dependencies=[Depends(require_internal_token)],
)


class RunStartedPayload(BaseModel):
    worker_id: str


class RunSuccessPayload(BaseModel):
    result: dict[str, Any] | None = None


class RunFailedPayload(BaseModel):
    error_message: str
    error_type: str | None = None


class RunTimeoutPayload(BaseModel):
    pass


class AppendLogPayload(BaseModel):
    level: str = "INFO"
    message: str
    extra: dict[str, Any] | None = None


class HeartbeatPayload(BaseModel):
    worker_id: str
    status: str = "idle"  # idle | busy
    current_run_id: str | None = None


def get_job_service(db: AsyncSession = Depends(get_db)) -> JobService:
    return JobService(db)


# ─── Run lifecycle ────────────────────────────────────────────────────────────

@router.post("/runs/{run_id}/started", status_code=status.HTTP_200_OK)
async def mark_started(
    run_id: uuid.UUID,
    payload: RunStartedPayload,
    service: JobService = Depends(get_job_service),
) -> dict[str, str]:
    try:
        await service.mark_run_started(run_id, payload.worker_id)
    except JobRunNotFoundError:
        raise HTTPException(404, "Run not found")
    except InvalidJobTransitionError as e:
        raise HTTPException(409, str(e))
    return {"status": "ok"}


@router.post("/runs/{run_id}/success", status_code=status.HTTP_200_OK)
async def mark_success(
    run_id: uuid.UUID,
    payload: RunSuccessPayload,
    service: JobService = Depends(get_job_service),
) -> dict[str, str]:
    try:
        await service.mark_run_success(run_id, payload.result)
    except JobRunNotFoundError:
        raise HTTPException(404, "Run not found")
    except InvalidJobTransitionError as e:
        raise HTTPException(409, str(e))
    return {"status": "ok"}


@router.post("/runs/{run_id}/failed", status_code=status.HTTP_200_OK)
async def mark_failed(
    run_id: uuid.UUID,
    payload: RunFailedPayload,
    service: JobService = Depends(get_job_service),
) -> dict[str, str]:
    try:
        await service.mark_run_failed(run_id, payload.error_message, payload.error_type)
    except JobRunNotFoundError:
        raise HTTPException(404, "Run not found")
    except InvalidJobTransitionError as e:
        raise HTTPException(409, str(e))
    return {"status": "ok"}


@router.post("/runs/{run_id}/timeout", status_code=status.HTTP_200_OK)
async def mark_timeout(
    run_id: uuid.UUID,
    service: JobService = Depends(get_job_service),
) -> dict[str, str]:
    try:
        await service.mark_run_timeout(run_id)
    except JobRunNotFoundError:
        raise HTTPException(404, "Run not found")
    except InvalidJobTransitionError as e:
        raise HTTPException(409, str(e))
    return {"status": "ok"}


@router.post("/runs/{run_id}/logs", status_code=status.HTTP_201_CREATED)
async def append_log(
    run_id: uuid.UUID,
    payload: AppendLogPayload,
    service: JobService = Depends(get_job_service),
) -> dict[str, str]:
    try:
        await service.append_log(run_id, payload.level, payload.message, payload.extra)
    except JobRunNotFoundError:
        raise HTTPException(404, "Run not found")
    return {"status": "ok"}


# ─── Worker heartbeat ─────────────────────────────────────────────────────────

@router.post("/workers/heartbeat", status_code=status.HTTP_200_OK)
async def worker_heartbeat(payload: HeartbeatPayload) -> dict[str, str]:
    worker_service = WorkerService()
    await worker_service.record_heartbeat(
        worker_id=payload.worker_id,
        status=payload.status,
        current_run_id=payload.current_run_id,
    )
    return {"status": "ok"}


@router.get("/workers", status_code=status.HTTP_200_OK)
async def list_workers() -> dict[str, Any]:
    worker_service = WorkerService()
    workers = await worker_service.list_workers()
    return {"workers": workers}

# ─── Queue maintenance ────────────────────────────────────────────────────────

@router.post("/queue/promote-delayed", status_code=status.HTTP_200_OK)
async def promote_delayed_jobs() -> dict[str, Any]:
    """Promote due delayed jobs to the immediate queue. Called by workers."""
    from app.queue.client import promote_delayed_jobs as _promote
    count = await _promote()
    return {"promoted": count}


# ─── Stale run detection ──────────────────────────────────────────────────────

@router.get("/runs/stale", status_code=status.HTTP_200_OK)
async def get_stale_runs(
    started_before: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return RUNNING runs that started before the cutoff time."""
    from datetime import datetime
    from sqlalchemy import select as sa_select
    from app.models.job import JobRun, JobStatus

    try:
        cutoff = datetime.fromisoformat(started_before)
    except ValueError:
        raise HTTPException(400, "Invalid started_before format. Use ISO 8601.")

    result = await db.execute(
        sa_select(JobRun).where(
            JobRun.status == JobStatus.RUNNING,
            JobRun.started_at < cutoff,
        ).limit(100)
    )
    runs = result.scalars().all()

    return {
        "runs": [
            {
                "id": str(r.id),
                "job_id": str(r.job_id),
                "worker_id": r.worker_id,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "attempt": r.attempt,
            }
            for r in runs
        ]
    }

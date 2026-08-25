import math
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_user
from app.db.session import get_db
from app.models.auth import User
from app.schemas.job import (
    JobCreate,
    JobLogResponse,
    JobResponse,
    JobRunRequest,
    JobRunResponse,
    JobUpdate,
    PaginatedResponse,
)
from app.services.job_service import (
    JobNotFoundError,
    JobRunNotFoundError,
    JobService,
)

router = APIRouter(prefix="/v1/jobs", tags=["jobs"], dependencies=[Depends(get_current_user)])


def get_job_service(db: AsyncSession = Depends(get_db)) -> JobService:
    return JobService(db)


# ─── Jobs ────────────────────────────────────────────────────────────────────

@router.post("", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
async def create_job(
    data: JobCreate,
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    job = await service.create_job(data)
    return JobResponse.model_validate(job)


@router.get("", response_model=PaginatedResponse[JobResponse])
async def list_jobs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = Query(None),
    service: JobService = Depends(get_job_service),
) -> PaginatedResponse[JobResponse]:
    jobs, total = await service.list_jobs(page=page, page_size=page_size, status=status)
    return PaginatedResponse(
        items=[JobResponse.model_validate(j) for j in jobs],
        total=total,
        page=page,
        page_size=page_size,
        pages=math.ceil(total / page_size) if total > 0 else 0,
    )


@router.get("/{job_id}", response_model=JobResponse)
async def get_job(
    job_id: uuid.UUID,
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    try:
        job = await service.get_job(job_id)
    except JobNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return JobResponse.model_validate(job)


@router.patch("/{job_id}", response_model=JobResponse)
async def update_job(
    job_id: uuid.UUID,
    data: JobUpdate,
    service: JobService = Depends(get_job_service),
) -> JobResponse:
    try:
        job = await service.update_job(job_id, data)
    except JobNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return JobResponse.model_validate(job)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_job(
    job_id: uuid.UUID,
    service: JobService = Depends(get_job_service),
) -> None:
    try:
        await service.delete_job(job_id)
    except JobNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")


# ─── Runs ─────────────────────────────────────────────────────────────────────

@router.post("/{job_id}/run", response_model=JobRunResponse, status_code=status.HTTP_202_ACCEPTED)
async def run_job(
    job_id: uuid.UUID,
    request: JobRunRequest | None = None,
    service: JobService = Depends(get_job_service),
) -> JobRunResponse:
    if request is None:
        request = JobRunRequest()
    try:
        run = await service.run_job(job_id, request)
    except JobNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return JobRunResponse.model_validate(run)


@router.get("/{job_id}/runs", response_model=PaginatedResponse[JobRunResponse])
async def list_runs(
    job_id: uuid.UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    service: JobService = Depends(get_job_service),
) -> PaginatedResponse[JobRunResponse]:
    try:
        runs, total = await service.list_runs(job_id, page=page, page_size=page_size)
    except JobNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return PaginatedResponse(
        items=[JobRunResponse.model_validate(r) for r in runs],
        total=total,
        page=page,
        page_size=page_size,
        pages=math.ceil(total / page_size) if total > 0 else 0,
    )


@router.get("/runs/{run_id}", response_model=JobRunResponse)
async def get_run(
    run_id: uuid.UUID,
    service: JobService = Depends(get_job_service),
) -> JobRunResponse:
    try:
        run = await service.get_run(run_id)
    except JobRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return JobRunResponse.model_validate(run)


@router.get("/runs/{run_id}/logs", response_model=list[JobLogResponse])
async def get_run_logs(
    run_id: uuid.UUID,
    service: JobService = Depends(get_job_service),
) -> list[JobLogResponse]:
    try:
        logs = await service.get_run_logs(run_id)
    except JobRunNotFoundError:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    return [JobLogResponse.model_validate(log) for log in logs]

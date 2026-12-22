"""
Job service - all business logic for job lifecycle.

Phase 2 additions:
- Idempotency: duplicate run requests return existing run
- Retry engine: failed/timeout runs are re-queued with backoff
- Dead-letter: runs that exhaust retries move to DEAD_LETTER
- Timeout: worker reports timeout, same retry path as failure
"""

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.idempotency import get_existing_run_id, store_run_id
from app.core.metrics import jobs_created_total, job_runs_total, job_run_duration_seconds, job_retries_total, jobs_dead_letter_total
from app.core.logging import get_logger
from app.core.retry import RetryPolicy
from app.models.job import Job, JobLog, JobRun, JobStatus, is_valid_transition
from app.queue.client import enqueue_job
from app.schemas.job import JobCreate, JobRunRequest, JobUpdate

logger = get_logger(__name__)


class JobNotFoundError(Exception):
    pass


class JobRunNotFoundError(Exception):
    pass


class InvalidJobTransitionError(Exception):
    pass


class JobService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ─── Jobs ────────────────────────────────────────────────────────────────

    async def create_job(self, data: JobCreate) -> Job:
        job = Job(
            name=data.name,
            handler=data.handler,
            description=data.description,
            default_payload=data.default_payload,
            timeout_seconds=data.timeout_seconds,
            max_retries=data.max_retries,
            status=JobStatus.CREATED,
        )
        self.db.add(job)
        await self.db.flush()
        logger.info("job_created", job_id=str(job.id), name=job.name)
        jobs_created_total.inc()
        return job

    async def get_job(self, job_id: uuid.UUID) -> Job:
        result = await self.db.execute(
            select(Job).where(Job.id == job_id, Job.deleted_at.is_(None))
        )
        job = result.scalar_one_or_none()
        if job is None:
            raise JobNotFoundError(f"Job {job_id} not found")
        return job

    async def list_jobs(
        self, page: int = 1, page_size: int = 20, status: str | None = None
    ) -> tuple[list[Job], int]:
        query = select(Job).where(Job.deleted_at.is_(None))
        if status:
            query = query.where(Job.status == status)
        count_query = select(func.count()).select_from(query.subquery())
        total = (await self.db.execute(count_query)).scalar_one()
        query = query.order_by(Job.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        jobs = (await self.db.execute(query)).scalars().all()
        return list(jobs), total

    async def update_job(self, job_id: uuid.UUID, data: JobUpdate) -> Job:
        job = await self.get_job(job_id)
        for field, value in data.model_dump(exclude_unset=True).items():
            setattr(job, field, value)
        await self.db.flush()
        return job

    async def delete_job(self, job_id: uuid.UUID) -> None:
        job = await self.get_job(job_id)
        job.deleted_at = datetime.now(timezone.utc)
        await self.db.flush()
        logger.info("job_deleted", job_id=str(job_id))

    # ─── Runs ─────────────────────────────────────────────────────────────────

    async def run_job(self, job_id: uuid.UUID, request: JobRunRequest) -> JobRun:
        job = await self.get_job(job_id)

        # ── Idempotency check ──────────────────────────────────────────────
        if request.idempotency_key:
            existing_run_id = await get_existing_run_id(
                str(job_id), request.idempotency_key
            )
            if existing_run_id:
                existing = await self.get_run(uuid.UUID(existing_run_id))
                logger.info(
                    "idempotency_short_circuit",
                    job_id=str(job_id),
                    run_id=existing_run_id,
                )
                return existing

        # ── Merge payload ──────────────────────────────────────────────────
        merged_payload: dict[str, Any] = {
            **(job.default_payload or {}),
            **(request.payload or {}),
        }

        run = JobRun(
            job_id=job.id,
            status=JobStatus.QUEUED,
            payload=merged_payload,
            attempt=1,
            idempotency_key=request.idempotency_key,
        )
        self.db.add(run)
        job.status = JobStatus.QUEUED
        await self.db.flush()

        # ── Store idempotency key ──────────────────────────────────────────
        if request.idempotency_key:
            await store_run_id(str(job_id), request.idempotency_key, str(run.id))

        await enqueue_job(
            job_id=str(job.id),
            run_id=str(run.id),
            handler=job.handler,
            payload=merged_payload,
            timeout_seconds=job.timeout_seconds,
            attempt=run.attempt,
        )
        logger.info("job_run_created", job_id=str(job_id), run_id=str(run.id))
        return run

    async def get_run(self, run_id: uuid.UUID) -> JobRun:
        result = await self.db.execute(
            select(JobRun)
            .where(JobRun.id == run_id)
            .options(selectinload(JobRun.logs))
        )
        run = result.scalar_one_or_none()
        if run is None:
            raise JobRunNotFoundError(f"Run {run_id} not found")
        return run

    async def list_runs(
        self, job_id: uuid.UUID, page: int = 1, page_size: int = 20
    ) -> tuple[list[JobRun], int]:
        await self.get_job(job_id)
        query = select(JobRun).where(JobRun.job_id == job_id)
        count_query = select(func.count()).select_from(query.subquery())
        total = (await self.db.execute(count_query)).scalar_one()
        query = query.order_by(JobRun.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
        runs = (await self.db.execute(query)).scalars().all()
        return list(runs), total

    async def get_run_logs(self, run_id: uuid.UUID) -> list[JobLog]:
        await self.get_run(run_id)
        result = await self.db.execute(
            select(JobLog).where(JobLog.run_id == run_id).order_by(JobLog.created_at)
        )
        return list(result.scalars().all())

    # ─── Worker callbacks ─────────────────────────────────────────────────────

    async def mark_run_started(self, run_id: uuid.UUID, worker_id: str) -> JobRun:
        run = await self.get_run(run_id)
        if not is_valid_transition(JobStatus(run.status), JobStatus.RUNNING):
            raise InvalidJobTransitionError(
                f"Cannot transition run {run_id} from {run.status} to RUNNING"
            )
        run.status = JobStatus.RUNNING
        run.started_at = datetime.now(timezone.utc)
        run.worker_id = worker_id
        job = await self.get_job(run.job_id)
        job.status = JobStatus.RUNNING
        await self.db.flush()
        return run

    async def mark_run_success(
        self, run_id: uuid.UUID, result: dict[str, Any] | None
    ) -> JobRun:
        run = await self.get_run(run_id)
        if not is_valid_transition(JobStatus(run.status), JobStatus.SUCCESS):
            raise InvalidJobTransitionError(
                f"Cannot transition run {run_id} from {run.status} to SUCCESS"
            )
        run.status = JobStatus.SUCCESS
        run.finished_at = datetime.now(timezone.utc)
        run.result = result
        job = await self.get_job(run.job_id)
        job.status = JobStatus.SUCCESS
        await self.db.flush()
        logger.info("job_run_success", run_id=str(run_id), duration_ms=run.duration_ms)
        job_runs_total.labels(status="success").inc()
        if run.duration_ms:
            job_run_duration_seconds.labels(handler=job.handler).observe(run.duration_ms / 1000)
        return run

    async def mark_run_failed(
        self,
        run_id: uuid.UUID,
        error_message: str,
        error_type: str | None = None,
    ) -> JobRun:
        run = await self.get_run(run_id)
        if not is_valid_transition(JobStatus(run.status), JobStatus.FAILED):
            raise InvalidJobTransitionError(
                f"Cannot transition run {run_id} from {run.status} to FAILED"
            )
        run.status = JobStatus.FAILED
        run.finished_at = datetime.now(timezone.utc)
        run.error_message = error_message
        run.error_type = error_type

        job = await self.get_job(run.job_id)

        # ── Retry or dead-letter ───────────────────────────────────────────
        policy = RetryPolicy(max_retries=job.max_retries)
        await self._apply_retry_or_dlq(run, job, policy, error_message, error_type)
        await self.db.flush()
        job_runs_total.labels(status="failed").inc()
        return run

    async def mark_run_timeout(
        self,
        run_id: uuid.UUID,
    ) -> JobRun:
        """Worker reports that the job timed out. Same retry path as failure."""
        run = await self.get_run(run_id)
        if not is_valid_transition(JobStatus(run.status), JobStatus.TIMEOUT):
            raise InvalidJobTransitionError(
                f"Cannot transition run {run_id} from {run.status} to TIMEOUT"
            )
        run.status = JobStatus.TIMEOUT
        run.finished_at = datetime.now(timezone.utc)
        run.error_message = f"Job timed out after {run.started_at and 'execution'}"
        run.error_type = "TimeoutError"

        job = await self.get_job(run.job_id)
        policy = RetryPolicy(max_retries=job.max_retries)
        await self._apply_retry_or_dlq(run, job, policy, run.error_message, "TimeoutError")
        await self.db.flush()
        return run

    async def _apply_retry_or_dlq(
        self,
        run: JobRun,
        job: Job,
        policy: RetryPolicy,
        error_message: str | None,
        error_type: str | None,
    ) -> None:
        """
        After a FAILED or TIMEOUT run:
        - If retries remain: create a new JobRun in QUEUED state + enqueue
        - Else: mark job DEAD_LETTER (no new run created)
        """
        if policy.should_retry(run.attempt):
            next_attempt = run.attempt + 1
            backoff = policy.backoff_seconds(run.attempt)

            new_run = JobRun(
                job_id=job.id,
                status=JobStatus.QUEUED,
                payload=run.payload,
                attempt=next_attempt,
                idempotency_key=None,  # retries don't inherit idempotency key
            )
            self.db.add(new_run)
            job.status = JobStatus.QUEUED
            await self.db.flush()

            await enqueue_job(
                job_id=str(job.id),
                run_id=str(new_run.id),
                handler=job.handler,
                payload=run.payload or {},
                timeout_seconds=job.timeout_seconds,
                attempt=next_attempt,
                delay_seconds=backoff,
            )
            job_retries_total.inc()
            logger.info(
                "job_retry_scheduled",
                job_id=str(job.id),
                run_id=str(new_run.id),
                attempt=next_attempt,
                backoff_seconds=round(backoff, 2),
            )
        else:
            job.status = JobStatus.DEAD_LETTER
            jobs_dead_letter_total.inc()
            logger.warning(
                "job_dead_letter",
                job_id=str(job.id),
                run_id=str(run.id),
                attempts=run.attempt,
                error=error_message,
            )

    async def append_log(
        self,
        run_id: uuid.UUID,
        level: str,
        message: str,
        extra: dict[str, Any] | None = None,
    ) -> JobLog:
        log = JobLog(run_id=run_id, level=level, message=message, extra=extra)
        self.db.add(log)
        await self.db.flush()
        return log

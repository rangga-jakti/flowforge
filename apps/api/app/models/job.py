"""
Job domain models.

State machine:
    CREATED → QUEUED → RUNNING → SUCCESS
                              ↘ FAILED → (RETRYING → QUEUED) | DEAD_LETTER
                              ↘ TIMEOUT → (RETRYING → QUEUED) | DEAD_LETTER
                              ↘ CANCELLED

Only SUCCESS and FAILED are implemented in V1.
RETRYING, TIMEOUT, CANCELLED, DEAD_LETTER slots are left clean for Phase 2.
"""

import uuid
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON, Uuid

from app.db.base import Base, TimestampMixin, UUIDMixin


class JobStatus(StrEnum):
    CREATED = "CREATED"
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    # Phase 2 - reserved
    RETRYING = "RETRYING"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"
    DEAD_LETTER = "DEAD_LETTER"


# Valid forward transitions
JOB_TRANSITIONS: dict[JobStatus, set[JobStatus]] = {
    JobStatus.CREATED: {JobStatus.QUEUED, JobStatus.CANCELLED},
    JobStatus.QUEUED: {JobStatus.RUNNING, JobStatus.CANCELLED},
    JobStatus.RUNNING: {
        JobStatus.SUCCESS,
        JobStatus.FAILED,
        JobStatus.TIMEOUT,
        JobStatus.CANCELLED,
    },
    JobStatus.FAILED: {JobStatus.RETRYING, JobStatus.DEAD_LETTER},
    JobStatus.TIMEOUT: {JobStatus.RETRYING, JobStatus.DEAD_LETTER},
    JobStatus.RETRYING: {JobStatus.QUEUED},
    # terminal states
    JobStatus.SUCCESS: set(),
    JobStatus.CANCELLED: set(),
    JobStatus.DEAD_LETTER: set(),
}


def is_valid_transition(current: JobStatus, next_status: JobStatus) -> bool:
    return next_status in JOB_TRANSITIONS.get(current, set())


class Job(Base, UUIDMixin, TimestampMixin):
    """A job definition - what to run and how."""

    __tablename__ = "jobs"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # The Python callable identifier, e.g. "mymodule.tasks.process_invoice"
    # In V1 we store the function name + payload; execution is handled by worker
    handler: Mapped[str] = mapped_column(String(512), nullable=False)

    # Default payload merged with run-time payload
    default_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    # Configurable defaults
    timeout_seconds: Mapped[int] = mapped_column(Integer, default=300, nullable=False)
    max_retries: Mapped[int] = mapped_column(Integer, default=3, nullable=False)

    # Current status (latest run's status is the canonical view)
    status: Mapped[str] = mapped_column(
        String(50), default=JobStatus.CREATED, nullable=False, index=True
    )

    # Soft delete
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    runs: Mapped[list["JobRun"]] = relationship("JobRun", back_populates="job", lazy="select")

    __table_args__ = (
        Index("ix_jobs_status_created_at", "status", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<Job id={self.id} name={self.name!r} status={self.status}>"


class JobRun(Base, UUIDMixin, TimestampMixin):
    """A single execution attempt of a job."""

    __tablename__ = "job_runs"

    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )

    status: Mapped[str] = mapped_column(
        String(50), default=JobStatus.QUEUED, nullable=False, index=True
    )

    # Merged payload for this specific run
    payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    # Which attempt number (1-based)
    attempt: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    # Idempotency support (Phase 2: enforced uniqueness per job)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)

    # Timing
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Worker that picked this up
    worker_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Result / error
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_type: Mapped[str | None] = mapped_column(String(255), nullable=True)

    job: Mapped["Job"] = relationship("Job", back_populates="runs")
    logs: Mapped[list["JobLog"]] = relationship(
        "JobLog", back_populates="run", lazy="select", order_by="JobLog.created_at"
    )

    __table_args__ = (
        Index("ix_job_runs_job_id_status", "job_id", "status"),
        Index("ix_job_runs_status_created_at", "status", "created_at"),
    )

    @property
    def duration_ms(self) -> int | None:
        if self.started_at and self.finished_at:
            # Ensure both are comparable (SQLite may return tz-naive)
            started = self.started_at.replace(tzinfo=timezone.utc) if self.started_at.tzinfo is None else self.started_at
            finished = self.finished_at.replace(tzinfo=timezone.utc) if self.finished_at.tzinfo is None else self.finished_at
            return int((finished - started).total_seconds() * 1000)
        return None

    def __repr__(self) -> str:
        return f"<JobRun id={self.id} job_id={self.job_id} status={self.status} attempt={self.attempt}>"


class JobLog(Base, UUIDMixin, TimestampMixin):
    """Captured log line from a job execution."""

    __tablename__ = "job_logs"

    run_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(), ForeignKey("job_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )

    level: Mapped[str] = mapped_column(String(20), default="INFO", nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    extra: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    run: Mapped["JobRun"] = relationship("JobRun", back_populates="logs")

    def __repr__(self) -> str:
        return f"<JobLog run_id={self.run_id} level={self.level}>"

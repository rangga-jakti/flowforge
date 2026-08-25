import uuid
from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")

# ─── Job ────────────────────────────────────────────────────────────────────

class JobCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    handler: str = Field(..., min_length=1, max_length=512)
    description: str | None = None
    default_payload: dict[str, Any] | None = None
    timeout_seconds: int = Field(default=300, ge=1, le=3600)
    max_retries: int = Field(default=3, ge=0, le=10)


class JobUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    default_payload: dict[str, Any] | None = None
    timeout_seconds: int | None = Field(None, ge=1, le=3600)
    max_retries: int | None = Field(None, ge=0, le=10)


class JobResponse(BaseModel):
    id: uuid.UUID
    name: str
    handler: str
    description: str | None
    default_payload: dict[str, Any] | None
    timeout_seconds: int
    max_retries: int
    status: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ─── Job Run ─────────────────────────────────────────────────────────────────

class JobRunRequest(BaseModel):
    payload: dict[str, Any] | None = None
    idempotency_key: str | None = Field(None, max_length=255)


class JobRunResponse(BaseModel):
    id: uuid.UUID
    job_id: uuid.UUID
    status: str
    payload: dict[str, Any] | None
    attempt: int
    idempotency_key: str | None
    started_at: datetime | None
    finished_at: datetime | None
    duration_ms: int | None
    worker_id: str | None
    result: dict[str, Any] | None
    error_message: str | None
    error_type: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# ─── Job Log ─────────────────────────────────────────────────────────────────

class JobLogResponse(BaseModel):
    id: uuid.UUID
    run_id: uuid.UUID
    level: str
    message: str
    extra: dict[str, Any] | None
    created_at: datetime

    model_config = {"from_attributes": True}


# ─── Pagination ──────────────────────────────────────────────────────────────

class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int
    pages: int

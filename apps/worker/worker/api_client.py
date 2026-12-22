"""
HTTP client for worker calls to the internal API.

Every request carries the shared INTERNAL_API_TOKEN in the
X-Internal-Token header.
"""

from typing import Any

import httpx

from worker.config import internal_headers, settings
from worker.logging import get_logger

logger = get_logger(__name__)

_client: httpx.AsyncClient | None = None


async def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            base_url=settings.API_BASE_URL,
            timeout=10.0,
            headers=internal_headers(),
        )
    return _client


async def close_client() -> None:
    global _client
    if _client and not _client.is_closed:
        await _client.aclose()


async def _post(path: str, data: dict[str, Any]) -> None:
    client = await get_client()
    try:
        resp = await client.post(path, json=data)
        resp.raise_for_status()
    except httpx.HTTPStatusError as e:
        logger.error("api_http_error", path=path, status=e.response.status_code)
        raise
    except Exception as e:
        logger.error("api_error", path=path, error=str(e))
        raise


async def report_started(run_id: str, worker_id: str) -> None:
    await _post(f"/internal/runs/{run_id}/started", {"worker_id": worker_id})


async def report_success(run_id: str, result: dict[str, Any] | None) -> None:
    await _post(f"/internal/runs/{run_id}/success", {"result": result})


async def report_failed(run_id: str, error_message: str, error_type: str | None) -> None:
    await _post(
        f"/internal/runs/{run_id}/failed",
        {"error_message": error_message, "error_type": error_type},
    )


async def report_timeout(run_id: str) -> None:
    await _post(f"/internal/runs/{run_id}/timeout", {})


async def append_log(
    run_id: str, level: str, message: str, extra: dict[str, Any] | None = None
) -> None:
    await _post(
        f"/internal/runs/{run_id}/logs",
        {"level": level, "message": message, "extra": extra},
    )


async def report_heartbeat(
    worker_id: str,
    status: str = "idle",
    current_run_id: str | None = None,
) -> None:
    await _post(
        "/internal/workers/heartbeat",
        {"worker_id": worker_id, "status": status, "current_run_id": current_run_id},
    )


async def promote_delayed() -> None:
    """Ask the API to promote any due delayed jobs."""
    client = await get_client()
    try:
        resp = await client.post("/internal/queue/promote-delayed")
        resp.raise_for_status()
    except Exception:
        # Non-critical, the next tick will retry
        pass

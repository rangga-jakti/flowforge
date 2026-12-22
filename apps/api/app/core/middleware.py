"""
Metrics middleware - instruments every HTTP request automatically.

Tracks:
- Request count by method + path + status
- Request duration by method + path

Paths are normalized to avoid high cardinality
(e.g. /v1/jobs/uuid-here → /v1/jobs/{job_id})
"""

import re
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from app.core.metrics import http_request_duration_seconds, http_requests_total

# Patterns to normalize dynamic path segments
_PATH_PATTERNS = [
    (re.compile(r"/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"), "/{id}"),
    (re.compile(r"/\d+"), "/{id}"),
]

_SKIP_PATHS = {"/health", "/health/ready", "/metrics", "/docs", "/redoc", "/openapi.json"}


def _normalize_path(path: str) -> str:
    for pattern, replacement in _PATH_PATTERNS:
        path = pattern.sub(replacement, path)
    return path


class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        path = request.url.path

        if path in _SKIP_PATHS:
            return await call_next(request)

        normalized = _normalize_path(path)
        method = request.method
        start = time.perf_counter()

        response = await call_next(request)

        duration = time.perf_counter() - start
        status = str(response.status_code)

        http_requests_total.labels(method=method, path=normalized, status_code=status).inc()
        http_request_duration_seconds.labels(method=method, path=normalized).observe(duration)

        return response

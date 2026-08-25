"""
FlowForge Observability — Prometheus metrics.

All metrics are defined here as module-level singletons.
Collectors are updated by middleware and service hooks.

Metrics exposed at GET /metrics (Prometheus text format).
"""

from prometheus_client import (
    Counter,
    Gauge,
    Histogram,
    CollectorRegistry,
    CONTENT_TYPE_LATEST,
    generate_latest,
)

# Use default registry — prometheus_client manages it globally
registry = CollectorRegistry(auto_describe=True)

# ─── API metrics ──────────────────────────────────────────────────────────────

http_requests_total = Counter(
    "flowforge_http_requests_total",
    "Total HTTP requests",
    ["method", "path", "status_code"],
)

http_request_duration_seconds = Histogram(
    "flowforge_http_request_duration_seconds",
    "HTTP request duration in seconds",
    ["method", "path"],
    buckets=[0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0],
)

# ─── Job metrics ──────────────────────────────────────────────────────────────

jobs_created_total = Counter(
    "flowforge_jobs_created_total",
    "Total jobs created",
)

job_runs_total = Counter(
    "flowforge_job_runs_total",
    "Total job run attempts",
    ["status"],  # success, failed, timeout, dead_letter
)

job_run_duration_seconds = Histogram(
    "flowforge_job_run_duration_seconds",
    "Job execution duration in seconds",
    ["handler"],
    buckets=[0.01, 0.05, 0.1, 0.5, 1.0, 5.0, 10.0, 30.0, 60.0, 300.0],
)

job_retries_total = Counter(
    "flowforge_job_retries_total",
    "Total job retry attempts",
)

jobs_dead_letter_total = Counter(
    "flowforge_jobs_dead_letter_total",
    "Total jobs moved to dead letter queue",
)

# ─── Queue metrics ────────────────────────────────────────────────────────────

queue_depth = Gauge(
    "flowforge_queue_depth",
    "Current number of jobs in the immediate queue",
)

queue_delayed_depth = Gauge(
    "flowforge_queue_delayed_depth",
    "Current number of jobs in the delayed queue",
)

# ─── Worker metrics ───────────────────────────────────────────────────────────

workers_active = Gauge(
    "flowforge_workers_active",
    "Number of active workers (heartbeat alive)",
)

workers_busy = Gauge(
    "flowforge_workers_busy",
    "Number of workers currently executing a job",
)

# ─── Auth metrics ─────────────────────────────────────────────────────────────

auth_registrations_total = Counter(
    "flowforge_auth_registrations_total",
    "Total user registrations",
)

auth_logins_total = Counter(
    "flowforge_auth_logins_total",
    "Total login attempts",
    ["success"],  # true, false
)

api_keys_created_total = Counter(
    "flowforge_api_keys_created_total",
    "Total API keys created",
)

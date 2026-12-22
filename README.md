# FlowForge

**Distributed Python job execution platform built from scratch.**

FlowForge is a portfolio engineering project that implements reliable background job execution with async workers, Redis-based queuing, retry semantics, idempotency, JWT + API key authentication, and full observability through Prometheus and Grafana.

This is not a wrapper around Celery or RQ. Every component of the execution engine is built from first principles.

```
Client
  |
  v
FastAPI (REST API)
  |
  +-- PostgreSQL (metadata, results, logs)
  |
  +-- Redis (job queue, delayed queue, heartbeats)
  |
  v
Python Worker
  |
  +-- Execute handler
  +-- Report result back to API
  +-- Heartbeat (stale run recovery)
  |
  v
Prometheus + Grafana (observability)
```

---

## Features

**Job Execution Engine**

- Async job queue backed by Redis LPUSH/BRPOP
- Delayed queue using Redis sorted sets (for retry backoff)
- Worker polls queue, executes handler, reports result back to API
- Full job lifecycle: CREATED -> QUEUED -> RUNNING -> SUCCESS / FAILED
- Configurable timeout per job

**Reliability**

- Exponential backoff retry with jitter (configurable max_retries per job)
- Dead letter queue for jobs that exhaust retries
- Worker heartbeat every 5 seconds
- Stale run detection: if a worker dies mid-execution, the job is automatically requeued
- Idempotency key support to prevent duplicate executions on network retry

**Authentication**

- JWT Bearer token (24h expiry), signed with HS256 through PyJWT
- API keys with `ff_` prefix, stored as SHA-256 hash (never plaintext)
- Both auth methods resolve to the same User model
- All job endpoints require authentication
- Worker callbacks under `/internal/*` require a shared
  `INTERNAL_API_TOKEN` sent in the `X-Internal-Token` header

**Observability**

- Prometheus metrics at `/metrics` (HTTP counters, job counters, queue depth, worker gauges)
- Grafana dashboard auto-provisioned on startup
- Structured JSON logging via structlog
- `/v1/metrics` JSON summary endpoint for dashboards

**Developer Experience**

- Swagger UI at `/docs`
- Alembic migrations (versioned, auto-applied on startup)
- Docker Compose for the full stack (API + Worker + PostgreSQL + Redis + Prometheus + Grafana)
- 94 passing tests (unit + integration, 1 skipped) with SQLite in-memory for fast local runs

---

## Stack

| Layer | Technology |
|---|---|
| API | FastAPI, Pydantic v2, Uvicorn |
| Database | PostgreSQL 16, SQLAlchemy 2 (async), Alembic |
| Queue | Redis 7 (list + sorted set) |
| Worker | Python asyncio |
| Auth | PyJWT (HS256), bcrypt |
| Observability | Prometheus, Grafana, structlog |
| Testing | pytest-asyncio, httpx, SQLite in-memory |
| Infrastructure | Docker, Docker Compose |

---

## Quick Start

**Requirements:** Docker with the Compose plugin

Secrets are read from a `.env` file that is never committed. Create
it first and replace every placeholder value:

```bash
git clone https://github.com/rangga-jakti/flowforge
cd flowforge
cp .env.example .env
# Edit .env and replace each placeholder. Generate values with:
#   openssl rand -hex 32
docker compose up --build
```

Compose refuses to start while a required variable is missing, so a
forgotten `.env` fails loudly instead of booting with known default
passwords. Use hex or another URL-safe alphabet for
`POSTGRES_PASSWORD`, because Compose embeds it in the API
`DATABASE_URL`.

Services:

| Service | URL |
|---|---|
| API | http://localhost:8000 |
| Swagger UI | http://localhost:8000/docs |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3000 |

Log in to Grafana with the `GRAFANA_ADMIN_USER` and
`GRAFANA_ADMIN_PASSWORD` values from your `.env` file. There are no
default credentials.

### Configuration

| Variable | Required | Notes |
|---|---|---|
| `POSTGRES_PASSWORD` | yes | Database password, also embedded in the API `DATABASE_URL` by Compose |
| `SECRET_KEY` | yes | Signs JWTs. At least 32 characters in production |
| `INTERNAL_API_TOKEN` | yes | Shared token the worker sends to `/internal/*`. Same value on API and worker |
| `GRAFANA_ADMIN_PASSWORD` | yes | Grafana admin password |
| `GRAFANA_ADMIN_USER` | no | Defaults to `admin` |
| `ENVIRONMENT` | no | `development` by default. `production` makes the API and worker refuse to start with missing, short, placeholder, or known default secrets, and with `DEBUG=true` |
| `DEBUG` | no | `false` by default |
| `CORS_ALLOWED_ORIGINS` | no | Comma-separated exact browser origins, for example `http://localhost:5173`. Empty means no cross-origin browser access. A wildcard is rejected, because requests are credentialed |

Running the API outside Compose uses `apps/api/.env.example` instead,
which takes a full `DATABASE_URL`.

---

## API Walkthrough

**1. Register and login**

```bash
curl -X POST http://localhost:8000/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email": "you@example.com", "password": "yourpassword"}'

curl -X POST http://localhost:8000/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "you@example.com", "password": "yourpassword"}'
# returns: { "access_token": "eyJ..." }
```

**2. Create a job**

```bash
curl -X POST http://localhost:8000/v1/jobs \
  -H "Authorization: Bearer <token>" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "add-numbers",
    "handler": "flowforge.demo.add",
    "default_payload": {"a": 10, "b": 32},
    "max_retries": 3,
    "timeout_seconds": 60
  }'
```

**3. Run it**

```bash
curl -X POST http://localhost:8000/v1/jobs/<job_id>/run \
  -H "Authorization: Bearer <token>"
```

**4. Check the result**

```bash
curl http://localhost:8000/v1/jobs/runs/<run_id> \
  -H "Authorization: Bearer <token>"

# {
#   "status": "SUCCESS",
#   "result": { "result": 42 },
#   "duration_ms": 104,
#   "worker_id": "worker-01"
# }
```

**5. Create an API key (for machine access)**

```bash
curl -X POST http://localhost:8000/v1/auth/api-keys \
  -H "Authorization: Bearer <token>" \
  -d '{"name": "ci-key"}'

# returns plaintext key once: ff_a1b2c3...
# use as: -H "X-API-Key: ff_a1b2c3..."
```

---

## Built-in Demo Handlers

These handlers are registered in the worker for testing the full pipeline:

| Handler | Description |
|---|---|
| `flowforge.demo.add` | Adds `a + b` from payload |
| `flowforge.demo.echo` | Returns payload unchanged |
| `flowforge.demo.slow` | Sleeps for `duration` seconds (timeout testing) |
| `flowforge.demo.fail` | Always raises an exception (retry testing) |

Production handlers are registered by mapping a string identifier to a Python callable in the worker's handler registry.

---

## Reliability Design

**Retry with exponential backoff**

```
Attempt 1 fails -> wait ~2s  -> attempt 2
Attempt 2 fails -> wait ~4s  -> attempt 3
Attempt 3 fails -> wait ~8s  -> attempt 4
Attempt 4 fails -> DEAD_LETTER
```

Backoff includes jitter (+-20%) to prevent thundering herd. Delay is implemented via a Redis sorted set: jobs are promoted to the immediate queue when their score (Unix timestamp) becomes due.

**Worker crash recovery**

```
Worker executing job
  |
  Worker crashes (OOM, network loss)
  |
  Heartbeat key expires in Redis (30s TTL)
  |
  Recovery loop detects stale RUNNING run
  |
  Run marked FAILED with error_type=WorkerLost
  |
  Retry policy applied -> job requeued
```

**Idempotency**

```
POST /v1/jobs/<id>/run
Idempotency-Key: abc123

First request  -> creates run, stores run_id in Redis (24h TTL)
Second request -> returns existing run, no new execution
```

---

## State Machine

```
CREATED -> QUEUED -> RUNNING -> SUCCESS
                            -> FAILED  -> RETRYING -> QUEUED
                                       -> DEAD_LETTER
                            -> TIMEOUT -> RETRYING -> QUEUED
                                       -> DEAD_LETTER
                            -> CANCELLED
```

Invalid transitions are rejected with HTTP 409.

---

## Observability

Prometheus metrics exposed at `/metrics`:

| Metric | Type | Description |
|---|---|---|
| `flowforge_jobs_created_total` | Counter | Total job definitions created |
| `flowforge_job_runs_total{status}` | Counter | Runs by outcome (success/failed/timeout) |
| `flowforge_job_run_duration_seconds` | Histogram | Execution duration by handler |
| `flowforge_job_retries_total` | Counter | Total retry attempts |
| `flowforge_jobs_dead_letter_total` | Counter | Jobs moved to DLQ |
| `flowforge_queue_depth` | Gauge | Jobs in immediate queue |
| `flowforge_queue_delayed_depth` | Gauge | Jobs in delayed (backoff) queue |
| `flowforge_workers_active` | Gauge | Workers with live heartbeat |
| `flowforge_workers_busy` | Gauge | Workers currently executing |
| `flowforge_http_requests_total` | Counter | HTTP requests by method/path/status |
| `flowforge_http_request_duration_seconds` | Histogram | HTTP latency by method/path |

Grafana dashboard is provisioned automatically at startup. Open `http://localhost:3000`, log in with the Grafana credentials from your `.env` file, and navigate to Dashboards -> FlowForge.

---

## Architecture Decisions

Engineering decisions are documented in `docs/decisions/`:

- **ADR-001** Redis as the job queue (vs PostgreSQL SKIP LOCKED, RabbitMQ, Kafka)
- **ADR-002** Explicit job state machine with transition enforcement
- **ADR-003** Redis-backed idempotency strategy (vs PostgreSQL unique constraint)
- **ADR-004** Worker crash recovery via heartbeat TTL

---

## Running Tests

Tests use SQLite in-memory and mock Redis/external calls. No Docker needed.

```bash
cd flowforge
pip install -r apps/api/requirements.txt -r apps/worker/requirements.txt
pip install pytest pytest-asyncio pytest-env aiosqlite

PYTHONPATH=apps/api:apps/worker pytest tests/ -v
```

Test environment values (including a test-only internal token) come
from `pyproject.toml` through pytest-env. The skipped test needs a
live PostgreSQL instance.

Output:

```
94 passed, 1 skipped
```

Test layers:

- Unit: state machine transitions, retry policy math, executor timeout/failure, production secret guards, CORS config, password and token compatibility
- Integration: full API lifecycle via HTTPX + SQLite (no network), auth flows, worker callbacks, internal token guard, metrics counters

---

## Project Structure

```
flowforge/
  apps/
    api/          FastAPI application
      app/
        core/     config, security, metrics, middleware, retry, idempotency
        models/   SQLAlchemy ORM (Job, JobRun, JobLog, User, APIKey)
        routers/  HTTP endpoints (jobs, auth, metrics, health, internal)
        services/ business logic (job lifecycle, auth, worker registry)
        queue/    Redis client (immediate + delayed queue)
        db/       session, base models, Alembic migrations
    worker/       async worker process
      worker/     poll loop, executor, heartbeat, recovery, API client
  infrastructure/
    prometheus/   scrape config
    grafana/      dashboard + datasource provisioning
  tests/
    unit/         state machine, executor, retry policy
    integration/  API, auth, phase 2 reliability, observability
  docs/
    decisions/    ADR-001 through ADR-004
```

---

## Limits

Honest boundaries of the current implementation:

- Delivery is at-least-once. A worker that dies after executing a
  handler but before reporting success causes a retry, so handlers
  should be idempotent.
- Handlers run in the worker process without sandboxing. Only run
  handler code you trust.
- Redis is a single instance in the Compose stack, with no
  authentication or TLS. The same goes for PostgreSQL, Prometheus,
  and Grafana ports published on the host. That setup is for local
  development, not a public deployment.
- `/metrics` and `/health` are unauthenticated, which is the usual
  Prometheus scraping model. Keep them on a private network in
  production.
- The internal token is a single shared secret for all workers.
  There is no per-worker identity or rotation mechanism yet.
- Tests run against SQLite with mocked Redis calls. They do not
  prove behavior against live PostgreSQL or Redis under load.

---

## Roadmap

- [ ] Scheduled jobs (cron-style triggers)
- [ ] Webhook triggers
- [ ] CLI (`flowforge jobs list`, `flowforge jobs run`)
- [ ] Python SDK
- [ ] Sandboxed handler execution (cgroups/namespace isolation)
- [ ] Multi-tenant organizations and projects
- [ ] Usage metering and billing

---

## Author

Built by Rangga Jakti as a flagship portfolio project demonstrating distributed systems engineering in Python.

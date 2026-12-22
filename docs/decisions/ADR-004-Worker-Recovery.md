# ADR-004: Worker Recovery via Heartbeat

**Status:** Accepted  
**Date:** 2026-08

## Context

Workers can die mid-execution (OOM kill, host failure, network partition). Without recovery, jobs stay in RUNNING state forever,  a silent failure that is worse than an explicit error.

## Decision

**Heartbeat:** Every worker sends `POST /internal/workers/heartbeat` every `WORKER_HEARTBEAT_INTERVAL` (default: 5s). The API stores `flowforge:workers:{worker_id}` in Redis with TTL = `WORKER_HEARTBEAT_TTL` (default: 30s). If the worker dies, the key expires.

**Stale run detection (Phase 2, implemented):** A background task (runs in the worker process) periodically:
1. Queries PostgreSQL for `JobRun` rows with `status = RUNNING` and `started_at < now() - WORKER_HEARTBEAT_TTL`
2. Checks if the associated `worker_id` is still alive in Redis
3. If dead: marks run FAILED with `error_type = WorkerLost`, triggers retry policy

**Why detect in the worker, not the API?**

Having the API detect stale workers requires a background task in the API process. This adds complexity and a failure mode (what if the API crashes during recovery?). Workers are already long-running processes with an event loop,  adding a detection coroutine is low-cost.

In Phase 3: a dedicated Scheduler service will handle this more reliably.

## Recovery flow

```
Worker-01 executing run-abc
    ↓
Worker-01 crashes (OOM)
    ↓
Heartbeat key flowforge:workers:worker-01 expires (30s)
    ↓
Worker-02 stale-run-detector fires
    ↓
Finds run-abc: status=RUNNING, worker_id=worker-01, alive=False
    ↓
Calls POST /internal/runs/{run-abc}/failed  { error_type: "WorkerLost" }
    ↓
Job service applies retry policy → new run queued
    ↓
Worker-02 (or another worker) picks it up
```

## Consequences

- Detection latency: up to `WORKER_HEARTBEAT_TTL` (30s) + detection poll interval. Acceptable for background jobs; not suitable for real-time SLAs.
- False positives: a very slow job could be considered dead if it doesn't yield back to the event loop for 30s. Mitigated by: heartbeat runs in a separate asyncio task, not blocked by job execution.
- At-least-once delivery: recovered jobs may execute twice if the original worker partially succeeded. Handlers should be idempotent where possible.

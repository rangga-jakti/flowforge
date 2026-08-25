# ADR-002: Job State Machine

**Status:** Accepted  
**Date:** 2026-08

## Context

Job execution is inherently stateful. We need clear semantics for what transitions are legal, and the system must enforce them to prevent data corruption (e.g. a job going from SUCCESS back to RUNNING).

## Decision

Implement an explicit state machine with a transition table checked on every status update.

```
CREATED → QUEUED → RUNNING → SUCCESS        (terminal)
                           ↘ FAILED  → RETRYING → QUEUED  (retry loop)
                                     ↘ DEAD_LETTER         (terminal)
                           ↘ TIMEOUT → RETRYING → QUEUED
                                     ↘ DEAD_LETTER
                           ↘ CANCELLED                     (terminal)
```

Enforcement: `is_valid_transition(current, next)` is called before every status update. Invalid transitions return HTTP 409.

## Why not just a status string with no enforcement?

Without enforcement, race conditions between multiple workers or duplicate API calls can produce inconsistent state. Explicit transitions make the system auditable and debuggable.

## Phase 1 vs Full State Machine

Phase 1 implements: CREATED, QUEUED, RUNNING, SUCCESS, FAILED.

Phase 2 adds: TIMEOUT, RETRYING, DEAD_LETTER.

CANCELLED is reserved — not yet implemented.

The transition table is defined once in `app/models/job.py` and is the single source of truth.

## Consequences

- Every worker callback must go through the transition check — no direct DB writes bypassing the service layer.
- RETRYING is a transient state (immediately transitions to QUEUED) — we track it at the `JobRun` level via `attempt` number rather than a separate run status.
- `Job.status` is a denormalized view of the latest run's status for fast querying. It is eventually consistent with `JobRun.status`.

# ADR-003: Idempotency Strategy

**Status:** Accepted  
**Date:** 2026-08

## Context

Network retries and client bugs can cause duplicate `POST /v1/jobs/{id}/run` requests. Without idempotency, a payment processor job could run twice, double-charging a customer.

## Decision

Support an optional `Idempotency-Key` header/body field on run requests.

**Storage:** Redis key `flowforge:idempotency:{job_id}:{key}` → `run_id`  
**TTL:** 24 hours  
**Scope:** Per job (same key on different jobs = different runs,  intentional)

**Flow:**
```
POST /jobs/{id}/run  { idempotency_key: "abc" }
    ↓
Check Redis: flowforge:idempotency:{job_id}:abc
    ↓ miss
Create JobRun → store run_id in Redis → enqueue
    ↓
Return 202 with run

POST /jobs/{id}/run  { idempotency_key: "abc" }  ← duplicate
    ↓
Check Redis: flowforge:idempotency:{job_id}:abc
    ↓ hit → run_id exists
Fetch and return existing JobRun (no new run created, no enqueue)
Return 202 with same run_id
```

## Why Redis and not PostgreSQL unique constraint?

PostgreSQL unique index on `(job_id, idempotency_key)` would also work, but:
- TTL / expiry is native to Redis; would require a cleanup job in PG
- Redis is already used for the queue; adding idempotency has zero operational cost
- The key does not need to survive a Redis restart (24h window acceptable)

## Consequences

- Idempotency is optional. Requests without a key always create a new run.
- If Redis is unavailable during idempotency check, the request proceeds without deduplication (fail-open). This is the safer trade-off vs. rejecting all run requests when Redis is down.
- The 24h TTL means very long delays between duplicate retries (>24h) will not be deduplicated,  documented behaviour.

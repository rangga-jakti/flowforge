# ADR-001: Redis as the Job Queue

**Status:** Accepted  
**Date:** 2026-08

## Context

FlowForge needs a message queue to dispatch job execution from the API to workers.
Options considered: Redis (list + sorted set), RabbitMQ, Kafka, PostgreSQL SKIP LOCKED, in-memory.

## Decision

Use Redis with two data structures:

- **Immediate queue:** `LPUSH` / `BRPOP` on a list,  O(1) push/pop, blocking pop is natively supported
- **Delayed queue:** sorted set (`ZADD` score = Unix timestamp),  enables retry backoff without an external scheduler

## Reasoning

| Criteria              | Redis | RabbitMQ | Kafka | PG SKIP LOCKED |
|-----------------------|-------|----------|-------|----------------|
| Operational simplicity | ✅    | ❌       | ❌    | ✅             |
| Already in stack       | ✅    | ❌       | ❌    | ✅             |
| Blocking pop           | ✅    | ✅       | ❌    | ✅             |
| Delayed delivery       | ✅ (zset) | ✅   | ❌   | partial        |
| Throughput             | ✅ high | ✅ high  | ✅✅  | medium         |
| At-least-once delivery | ✅ (with ACK pattern) | ✅ | ✅ | ✅ |

PostgreSQL SKIP LOCKED was a strong contender (removes Redis dependency), but Redis is already needed for idempotency keys and worker heartbeats, so adding queue cost is near zero.

Kafka is correct at 100k+ msg/sec scale with replay requirements. Not justified yet.

## Consequences

- Workers that die after BRPOP but before reporting success will lose the message. Mitigated by: heartbeat TTL + stale run recovery (Phase 2).
- Redis sorted set polling (delayed promotion) runs in the worker background loop every 1s. Acceptable for retry use case; sub-second precision not needed.
- Migration path to Redis Streams or RabbitMQ is clean because queue interaction is isolated to `app/queue/client.py`.

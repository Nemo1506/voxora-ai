# ADR-003: Durable Event Bus & Asynchronous Worker Decoupling

- **Status:** Accepted
- **Date:** 2026-12-21
- **Context:** Running QA scoring, SLA checks, RCA summary drafting, analytics aggregation, and external webhook deliveries synchronously inside the WebSocket voice turn would inflate tail latency and risk dropping calls when downstream services stall.

## Decision

Introduce a pluggable **`EventBus`** abstraction:
- **Default (`sqlite`):** Durable SQLite-WAL event table with consumer claims (`PENDING → PROCESSING → COMPLETED | DEAD_LETTER`), exponential backoff with jitter, max-attempt cap, and DLQ replay API.
- **Distributed (`redis`):** Redis Streams adapter (`XADD` / `XREADGROUP` / `XACK`) selected via `EVENT_BUS_BACKEND=redis` for multi-host scaling.

All non-critical post-turn and post-call workflows execute inside `voxora.distributed.worker`, runnable either embedded or as an independent OS process.

## Consequences

- **Positive:** Voice turn P99 latency stays isolated from slow webhooks or analytics jobs; transient failures automatically retry and poison messages land inspectably in the DLQ rather than silently disappearing.
- **Negative:** Eventual consistency (typically < 1 s) for post-call QA scores and webhook delivery.

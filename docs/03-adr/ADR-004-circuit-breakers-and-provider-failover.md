# ADR-004: Provider Circuit Breakers & Graceful Failover

- **Status:** Accepted
- **Date:** 2026-12-21
- **Context:** External STT, LLM, and TTS APIs suffer transient rate limits, timeouts, and regional outages. Without protection, failing providers cause cascading request pile-ups and dead silence on active calls.

## Decision

Wrap each AI stage (`stt`, `llm`, `tts`) in a stateful **Circuit Breaker** (`CLOSED → OPEN → HALF_OPEN`):
- After `failure_threshold` consecutive errors, the breaker opens for `recovery_timeout_s`.
- While `OPEN`, calls fail fast (< 1 ms) and route directly to the configured fallback adapter (e.g., `GeminiLLMAdapter → DeterministicHelpdeskAgent`, `EdgeTTSAdapter → SynthesizedToneFallback`).
- After the cooldown window, a single probe transitions the breaker to `HALF_OPEN`; success closes it, failure re-opens it.

Operators can inspect live breaker states and inject synthetic faults in the Distributed Telemetry UI to demonstrate resilience live.

## Consequences

- **Positive:** Zero hung voice calls during upstream incidents; clear SLO telemetry; demonstrable fault-tolerance during live evaluations.
- **Negative:** Fallback adapter may produce simpler phrasing or synthetic audio than the primary cloud provider.

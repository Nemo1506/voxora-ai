# ADR-001: Modular Cascaded Voice Pipeline vs. Native Speech-to-Speech

- **Status:** Accepted
- **Date:** 2026-12-21
- **Context:** Voxora AI serves enterprise IT helpdesks requiring multi-tenant auditability, PII redaction, deterministic tool approval gates, provider portability, and guaranteed offline live-demo capability.

## Decision

Implement a **modular cascaded pipeline** (`VAD → STTEngine → Hybrid RAG → LLMEngine → ToolRegistry → TTSEngine`) defined via Python `Protocol` ports and concrete swappable adapters.

## Alternatives Considered

1. **Native Speech-to-Speech (single proprietary WebSocket model):** Lower raw latency (~300–500 ms), but locks the platform to one vendor, complicates pre-storage PII redaction and deterministic tool validation, and cannot run offline without API keys.
2. **Legacy IVR + Menu Trees:** High determinism, zero flexibility, poor user experience.

## Consequences

- **Positive:** Independent testing and benchmarking of every stage; seamless circuit-breaker failover between Gemini (`gemini-4-hydrogen`), OpenAI-compatible endpoints (Ollama/vLLM), and the local deterministic agent; zero-key live demo support; clean text boundary for PII redaction and prompt-injection filtering.
- **Negative:** Higher theoretical latency floor (~600–1,400 ms vs. ~350 ms native S2S).
- **Mitigation:** Sentence/clause-boundary chunking streams TTS audio while later tokens are still generating, plus per-stage latency waterfall instrumentation.

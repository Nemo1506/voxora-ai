# API & Real-Time WebSocket Protocol Specification — Voxora AI

## 1. Authentication

All `/api/v1/*` endpoints (except `/api/v1/auth/login` and health endpoints) accept either:
- `Authorization: Bearer <hmac-signed-token>`
- `X-API-Key: <tenant-api-key>`

WebSocket connections (`/ws/voice/{session_id}?token=<token>` or `?api_key=<key>`) validate auth and enforce tenant isolation before accepting frames.

---

## 2. Primary API Contracts (Voxora AI)

| Method | Path | Role | Purpose |
|---|---|---|---|
| `POST` | `/api/v1/auth/register` | Public | Register a new account (validated, audit-logged, returns JWT) |
| `POST` | `/api/v1/auth/login` | Public | Issue HMAC-SHA256 bearer token |
| `POST` | `/api/v1/conversations/start` | Agent+ | Start conversation + emit `conversation.started` |
| `POST` | `/api/v1/conversations/message` | Agent+ | Process turn via 6-agent LangGraph + tools + citations |
| `GET` | `/api/v1/conversations/{id}` | Any | Retrieve transcript, tool calls, latency & QA summary |
| `POST` | `/api/v1/conversations/{id}/end` | Agent+ | End conversation + emit `conversation.completed` |
| `GET` | `/api/v1/customers/{id}` | Any | Customer profile + orders (PIN hash never returned) |
| `GET` | `/api/v1/orders/{order_id}` | Any | Order details, tracking timeline & change eligibility |
| `PATCH` | `/api/v1/orders/{order_id}/address` | Agent+ | Policy-checked address update + audit hash + `order.updated` |
| `POST` | `/api/v1/knowledge/upload` | Supervisor+ | Upload `.pdf`, `.docx`, `.md`, `.txt` into RAG |
| `POST` | `/api/v1/knowledge/query` | Any | Query Qdrant/Hybrid RAG with citations & scores |
| `GET` | `/api/v1/analytics/overview` | Any | Containment, CSAT, sentiment, tokens & estimated cost |
| `GET` | `/api/v1/analytics/conversations` | Any | Conversation analytics reports & call history |

All protected endpoints enforce bearer/API-key authorization, Pydantic input validation, per-tenant token-bucket rate limiting, and append-only SHA-256 hash-chained audit logs.

---

## 3. Additional Platform Endpoints

| Method | Path | Role | Purpose |
|---|---|---|---|
| `GET` | `/healthz` | Public | Liveness probe |
| `GET` | `/readyz` | Public | Readiness probe (DB, KB index, event bus) |
| `GET` | `/metrics` | Public | Prometheus exposition metrics |
| `POST` | `/api/v1/auth/login` | Public | Issue signed bearer token for demo/user credentials |
| `GET` | `/api/v1/auth/me` | Any | Active user, tenant, and permissions |
| `GET` | `/api/v1/tenants` | Admin | List tenants |
| `GET` | `/api/v1/system/status` | Any | Provider adapters, circuit breaker states, worker stats |
| `GET` | `/api/v1/sessions` | Any | List tenant voice sessions |
| `POST` | `/api/v1/sessions` | Agent+ | Create a new voice session |
| `GET` | `/api/v1/sessions/{id}` | Any | Full session transcript, turns, latency waterfalls, QA report |
| `POST` | `/api/v1/sessions/{id}/end` | Agent+ | Finalize session & enqueue post-call worker job |
| `GET` | `/api/v1/tickets` | Any | List incident tickets (filter by status/severity) |
| `POST` | `/api/v1/tickets` | Agent+ | Create incident ticket |
| `PATCH` | `/api/v1/tickets/{id}` | Agent+ | Update status, assignee, or escalation notes |
| `GET` | `/api/v1/kb` | Any | List indexed IT helpdesk runbooks |
| `POST` | `/api/v1/kb/search` | Any | Hybrid RAG search debug (BM25, TF-IDF, RRF breakdown) |
| `POST` | `/api/v1/kb` | Supervisor+ | Ingest & live-index a new Markdown runbook |
| `GET` | `/api/v1/audit` | Supervisor+ | Query PII-redacted audit ledger |
| `GET` | `/api/v1/audit/verify` | Supervisor+ | Recompute and verify SHA-256 hash chain |
| `GET` | `/api/v1/distributed/state` | Any | Circuit breakers, event queue counts, DLQ, traces |
| `POST` | `/api/v1/distributed/breakers/{stage}/fault` | Admin | Inject synthetic provider fault (for chaos/failover demo) |
| `POST` | `/api/v1/distributed/breakers/{stage}/reset` | Admin | Reset breaker to CLOSED |
| `POST` | `/api/v1/distributed/dlq/replay` | Admin | Replay dead-letter events back to PENDING |
| `POST` | `/api/v1/distributed/providers` | Admin | Switch active STT/LLM/TTS provider mode |

---

## 3. Full-Duplex Voice WebSocket Protocol (`/ws/voice/{session_id}`)

### Client → Server

1. **Binary frames:** Raw PCM16 little-endian mono audio at `16,000 Hz` (e.g., 512–1,024 samples per frame = 32–64 ms).
2. **JSON control messages:**
   - `{"type": "audio.start", "sample_rate": 16000, "mode": "vad" | "ptt"}`
   - `{"type": "audio.end"}` (manual flush for Push-to-Talk)
   - `{"type": "text.input", "text": "...", "speak": true}` (live demo text fallback / accessibility)
   - `{"type": "control.interrupt"}` (explicit client barge-in signal)
   - `{"type": "control.config", "redact_pii": true, "speak": true, "llm_provider": "..."}`
   - `{"type": "ping", "ts": 123456}`

### Server → Client

1. **Binary frames:** Synthesized TTS audio chunks (MP3 for Edge-TTS or WAV for PCM fallback), preceded by `tts.meta` indicating codec, `epoch`, and `clause_index`.
2. **JSON events:**
   - `session.ready`: `{session_id, tenant_id, providers, trace_id}`
   - `vad.state`: `{speaking: bool, rms_dbfs: float, epoch: int}`
   - `control.interrupt`: `{reason, dropped_epoch, new_epoch}` (client immediately stops playback!)
   - `stt.final`: `{epoch, text, redacted_text, latency_ms, provider}`
   - `rag.citations`: `{epoch, latency_ms, hits: [{doc_id, title, section, bm25, tfidf, rrf, snippet}]}`
   - `tool.call` / `tool.result`: `{epoch, name, risk_tier, args, result, audit_hash, latency_ms}`
   - `llm.delta`: `{epoch, delta}`
   - `llm.final`: `{epoch, text, redacted_text, ttft_ms, total_ms, provider, fallback_used}`
   - `tts.meta`: `{epoch, clause_index, mime_type, provider, fallback_used}`
   - `tts.done`: `{epoch, clauses, ttfa_ms}`
   - `turn.metrics`: `{epoch, trace_id, vad_ms, stt_ms, rag_ms, llm_ttft_ms, llm_total_ms, tts_ttfa_ms, e2e_ms, guardrails}`
   - `guardrail.alert`: `{epoch, flags: [...], severity}`
   - `error`: `{code, message, recoverable}`

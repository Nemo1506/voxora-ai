# Phase 10 — Final Project Presentation Deck · Voxora AI

**Presenter Guide:** 12 crisp slides (~10–12 minutes total + 3-minute live demo + Q&A).

---

### Slide 1 — Title
- **Voxora AI** — Enterprise Autonomous Voice Intelligence Platform
- *Initial Vertical:* E-Commerce Customer Support
- Subtitle: *Full-duplex voice AI · 6-Agent LangGraph · Qdrant/Hybrid RAG · Kafka Event Pipeline · Compliance-First*

### Slide 2 — The Problem
- E-commerce brands handle hundreds–thousands of repetitive daily calls (WISMO, address edits, returns).
- Legacy IVR trees frustrate callers; human queues spike during sales events.
- Naive LLM chatbots fail on authentication, policy enforcement, latency, and auditability.

### Slide 3 — Our Solution: Voxora AI (9-Step Flow)
- Example: *"I ordered a laptop three days ago. Where is my order? And I want to change the delivery address."*
- Walks through: Voice → STT → Intent → **Auth Gate** → Order Lookup → Policy Check → Execute or Escalate → Natural TTS → Analytics Report.

### Slide 4 — System Architecture (Target Enterprise Stack)
- Show Mermaid diagram from [02-architecture.md](./02-architecture.md):
  - `LiveKit / WebRTC` → `API Gateway` → `Voice Processing Service` → `LangGraph (6 Agents)` → `Qdrant RAG` → `LLM Engine` → `Order / Customer / Support Services` → `TTS`.
  - Event-Driven Plane: `Apache Kafka` → `Analytics`, `Notification`, `Logging` Workers + `Redis` + `PostgreSQL`.

### Slide 5 — 6-Agent LangGraph Orchestrator
- `IntentAgent` → `Security/PolicyAgent` → (`KnowledgeAgent` || `OrderManagementAgent` || `CustomerSupportAgent`) → `ResponseAgent`.
- Highlight conditional routing, bounded retries, state management, and automatic human handoff.

### Slide 6 — RAG Engine (PDF / DOCX / Markdown + Qdrant)
- Upload company PDF/DOCX policies via `POST /api/v1/kb/upload` → extract → chunk → embed → store in Qdrant / Hybrid BM25+TF-IDF+RRF.
- Citations displayed per turn (`doc_id`, section, BM25/TF-IDF/RRF scores).

### Slide 7 — Security, Privacy & Compliance
- Hard `requires_customer_auth` gate inside `ToolRegistry` (prevents LLM hallucinations from leaking orders).
- Pre-persistence PII & 4-digit PIN redaction.
- Prompt-injection guardrail alerts.
- Tamper-evident **SHA-256 hash-chained audit ledger** with live `/api/v1/audit/verify`.

### Slide 8 — Event-Driven Infrastructure (Kafka + Idempotency + DLQ)
- Canonical topics & events: `conversation.started`, `transcription.completed`, `intent.detected`, `order.updated`, `conversation.completed`, `analytics.generated`.
- Idempotent consumer dedup ledger (`processed_events`), exponential backoff + jitter, DLQ replay, and circuit breakers (`CLOSED / OPEN / HALF_OPEN`).

### Slide 9 — Live Demo (3 Minutes)
1. **Unauthenticated call:** Ask about the laptop order + address change → Voxora refuses to disclose order data and asks for verification.
2. **Maya Sharma (`processing` laptop `ORD-88421`):** Verify PIN `4821` → address change ALLOWED → update to Indiranagar → verify live change in **Orders & Analytics**.
3. **Rohan Kapoor (`shipped` laptop `ORD-88109`):** Verify PIN `9104` → blocked by policy → auto-escalated to `logistics-tier2`.
4. **Chaos & Compliance:** Trip LLM circuit breaker `OPEN` (failover keeps working) + click **Verify Chain Integrity** (`VALID`).

### Slide 10 — Evaluation & Benchmark Results
- **Golden Evaluation Suite (`evals/run_evals.py`):**
  - RAG Recall@1: **90%+**, Recall@3: **100%**, MRR: **0.95** (`< 0.2 ms` local retrieval)
  - Intent Accuracy: **100%**
  - Guardrail & PII Detection: **100%**
- **Load Benchmark (`benchmarks/load_test.py`):** `26+ turns/sec`, P50 `~200 ms`, audit chain **100% valid**.

### Slide 11 — 10-Phase Engineering Pipeline & Deployment
- Summary of Phases 1–10 (Research → FastAPI/DB → Voice → Gemini LLM + Cost Tracking → 6-Agent LangGraph → PDF/DOCX RAG → Kafka/Workers → Dashboard → Testing/Docker/K8s → Presentation).
- Full `docker-compose.yml` (`postgres`, `redis`, `qdrant`, `kafka`, `livekit`, `api-gateway`, 3 workers, `prometheus`), K8s HPA, GitHub Actions CI.

### Slide 12 — Q&A & Roadmap
- Dense neural embeddings (`gemini-embedding-001`) synced to Qdrant, live telephony SIP trunking (Twilio/LiveKit SIP), multi-language code-switching, automated A/B prompt evals.

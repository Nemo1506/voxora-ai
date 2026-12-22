<div align="center">

# Voxora AI

### Enterprise Autonomous Voice Intelligence Platform

*Full-duplex AI voice agent for E-Commerce Customer Support — combining a 6-agent LangGraph orchestrator, hybrid Qdrant-ready RAG, Kafka-compatible event processing, 9 modular microservices, tamper-evident auditing, and an enterprise observability console.*

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Microservices-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Tests](https://img.shields.io/badge/Tests-29%2F29%20Passing-22c55e)](#verified-evaluation--test-results)
[![Eval](https://img.shields.io/badge/RAG%20Recall%403-100%25-38bdf8)](#verified-evaluation--test-results)
[![Zero-Key Ready](https://img.shields.io/badge/Live%20Demo-Zero%20API%20Keys%20Required-8b5cf6)](#quickstart)
[![Live App](https://img.shields.io/badge/Live%20App-Render-009688?style=for-the-badge)](https://voxora-ai-itoc.onrender.com)

> **🌐 Live Public Demo:** https://voxora-ai-itoc.onrender.com · **Swagger Docs:** https://voxora-ai-itoc.onrender.com/docs

[Architecture](#-system-architecture) · [9-Step Call Flow](#-the-9-step-autonomous-call-flow) · [Microservices](#-backend-microservices) · [API Contracts](#-api-contracts) · [Evaluations](#-verified-evaluation--test-results) · [Quickstart](#-quickstart) · [Docs](#-documentation)

</div>

---

## Why Voxora AI?

E-commerce companies handle hundreds to thousands of repetitive inbound calls every day (*"Where is my order?"*, *"Change my delivery address"*, *"Return a damaged item"*).

| Approach | Limitation |
|---|---|
| **Human-only call centers** | Queue spikes, high cost-per-call, agent burnout |
| **Traditional IVR trees** | Rigid keypress menus, poor CX, high abandonment |
| **Generic LLM chatbots** | No voice barge-in, weak auth gates, ungrounded hallucinations, no audit trail |

**Voxora AI** is engineered as a production-style software product — not a notebook or Streamlit wrapper — solving these gaps with **real-time voice ergonomics, mandatory in-call authentication, deterministic fulfillment policies, fault-tolerant event processing, and measurable evaluations**.

---

## The 9-Step Autonomous Call Flow

> **Customer:** *"I ordered a laptop three days ago. Where is my order? And I want to change the delivery address."*

1. **Voice Capture & VAD** — Streams 16 kHz PCM16 audio via Web Audio API with adaptive Voice Activity Detection & epoch-based barge-in interruption.
2. **Speech-to-Text (STT)** — Transcribes audio via swappable `FasterWhisperAdapter` (local INT8) or `MockSTTAdapter`.
3. **Intent Detection** — Classifies intent & extracts entities (`order_id`, `email`, `pin_present`, `new_address`).
4. **Customer Authentication Gate** — **Hard-blocks** order/account tools (`requires_customer_auth=True`) until email + 4-digit PIN (or phone last-4) is verified.
5. **Order Lookup** — Retrieves live order state and carrier checkpoint timeline from persistent storage.
6. **Policy Eligibility Check** — Evaluates fulfillment rules (`processing`/`packed` → free edit allowed; `shipped`/`out_for_delivery` → blocked, carrier intercept required).
7. **Authorized Execution or Escalation** — Updates shipping address (with SHA-256 audit hash) *or* creates a warm-transfer escalation packet to `logistics-tier2`.
8. **Streaming Speech Synthesis (TTS)** — Clause-streamed neural speech (`EdgeTTSAdapter`) or offline WAV fallback, cancellable mid-sentence on user interruption.
9. **Analytics & Memory** — Emits Kafka-compatible domain events to async workers, generates post-call analytics (CSAT, QA, sentiment, containment, tokens/cost), and updates access-controlled cross-session customer memory.

---

## System Architecture

```mermaid
flowchart TB
    Customer["Customer / Operator Browser"] --> WebUI["Web Voice Console (Web Audio API + ES Modules)"]
    WebUI <-->|"WS PCM16 / LiveKit JWT"| GW["API Gateway (FastAPI :8080)"]
    GW --> VPS["Voice Processing Service (VAD + Epoch Barge-in + STT/TTS)"]
    VPS --> Orch["AI Orchestrator — 6-Agent LangGraph StateGraph"]

    subgraph Agents["Multi-Agent DAG (Parallel Stages + Retries)"]
        Intent["Intent Agent"]
        Sec["Security / Policy Agent"]
        KB["Knowledge Agent"]
        OrderA["Order Management Agent"]
        SuppA["Customer Support Agent"]
        Resp["Response Agent"]
    end

    Orch --> Intent & Sec
    Intent & Sec --> KB & OrderA & SuppA
    KB --> Qdrant["RAG Engine + Qdrant Vector DB (BM25 + TF-IDF + RRF)"]
    OrderA & SuppA --> Services["Domain Services (Order | Customer | Support)"]
    KB & OrderA & SuppA --> Resp
    Resp --> TTS["Clause-Streamed TTS"]

    subgraph Events["Event-Driven Infrastructure"]
        Kafka["Apache Kafka / Durable WAL Broker"]
        W1["Analytics Worker"]
        W2["Notification Worker"]
        W3["Logging Worker"]
        Redis["Redis Session Cache"]
        PG["PostgreSQL System of Record"]
    end

    VPS -.->|"Canonical Events"| Kafka
    Kafka --> W1 & W2 & W3
    Orch <--> Redis
    Services <--> PG
```

### Core Engineering Differentiators

- **6-Agent LangGraph Orchestrator** — Parallel fan-out (`Intent || Security/Policy` → `Knowledge || Order || Support` → `Response`), conditional routing, bounded retries, state management, and automatic human handoff.
- **Adaptive Conversational Memory** — Cross-session `customer_memory` strictly scoped by `(tenant_id, verified_customer_id)`. Unauthenticated callers, other customers, and other tenants always receive `[]`.
- **Hybrid RAG + PDF/DOCX Upload** — Upload `.pdf`, `.docx`, `.md`, or `.txt` policies via `/api/v1/knowledge/upload`. Combines Okapi BM25 + sublinear TF-IDF cosine (bigrams) via Reciprocal Rank Fusion (`k=60`) with a Qdrant REST adapter.
- **Security & Compliance by Design** — HMAC-SHA256 bearer/API-key auth, multi-tenant isolation, RBAC (`viewer`, `agent`, `supervisor`, `admin`), prompt-injection screening, pre-persistence PII/PIN redaction, and a **SHA-256 hash-chained audit ledger** verifiable via `/api/v1/audit/verify`.
- **Resilience & Observability** — Per-stage circuit breakers (`CLOSED / OPEN / HALF_OPEN`) with chaos fault injection, per-tenant token-bucket rate limiting, idempotent event consumers (`processed_events`), DLQ replay, OpenTelemetry trace spans, and Prometheus `/metrics`.

---

## Backend Microservices

Every service is runnable independently under `backend/` (and `services/`):

| Service | Port | Entrypoint | Responsibility |
|---|---|---|---|
| **API Gateway** | `8080` | `backend/api_gateway/app.py` | Routing, auth validation, rate limiting & WebSocket termination |
| **Auth Service** | `8001` | `backend/auth_service/app.py` | Registration, login, JWT issuing/verification & RBAC |
| **Voice Service** | `8002` | `backend/voice_service/app.py` | Audio streaming, VAD, STT/TTS & LiveKit token minting |
| **AI Orchestrator** | `8003` | `backend/ai_orchestrator/app.py` | 6-Agent LangGraph workflows, routing & retries |
| **RAG Service** | `8004` | `backend/rag_service/app.py` | PDF/DOCX/MD ingestion, chunking & Qdrant/Hybrid retrieval |
| **Customer Service** | `8005` | `backend/customer_service/app.py` | Customer profiles, loyalty tiers & identity verification |
| **Order Service** | `8006` | `backend/order_service/app.py` | Order tracking, policy checks, address edits, returns & cancels |
| **Analytics Service** | `8007` | `backend/analytics_service/app.py` | Post-call reports, sentiment, CSAT, tokens & cost tracking |
| **Notification Service** | `8008` | `backend/notification_service/app.py` | Email, SMS, escalation alerts & webhook dispatch |

---

## API Contracts

Interactive OpenAPI / Swagger docs are served live at `http://127.0.0.1:8080/docs`.

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/v1/auth/register` | Register a new account (validated, audit-logged) |
| `POST` | `/api/v1/auth/login` | Authenticate & receive signed bearer JWT |
| `POST` | `/api/v1/conversations/start` | Create session & emit `conversation.started` |
| `POST` | `/api/v1/conversations/message` | Execute turn via 6-agent LangGraph + tools + citations |
| `GET` | `/api/v1/conversations/{id}` | Retrieve redacted transcript, tools & waterfall metrics |
| `POST` | `/api/v1/conversations/{id}/end` | Finalize call & emit `conversation.completed` |
| `GET` | `/api/v1/customers/{id}` | Tenant-isolated customer profile & order summary |
| `GET` | `/api/v1/orders/{order_id}` | Order details, tracking timeline & eligibility flag |
| `PATCH` | `/api/v1/orders/{order_id}/address` | Policy-checked address update + SHA-256 audit hash |
| `POST` | `/api/v1/knowledge/upload` | Upload `.pdf`, `.docx`, `.md`, or `.txt` into RAG |
| `POST` | `/api/v1/knowledge/query` | Hybrid / Qdrant policy search with citation scores |
| `GET` | `/api/v1/analytics/overview` | Containment, CSAT, QA, sentiment, tokens & cost |
| `GET` | `/api/v1/analytics/conversations` | Post-call analytics reports & call history |
| `WS` | `/ws/voice/{session_id}` | Full-duplex binary PCM16 + JSON event stream |
| `GET` | `/api/v1/audit/verify` | Verify integrity of SHA-256 hash-chained audit ledger |
| `GET` | `/api/v1/evaluations/latest` | Serve latest reproducible 8-metric evaluation report |
| `GET` | `/metrics` | Prometheus exposition metrics |

Full protocol spec: [`docs/04-api-and-protocols.md`](./docs/04-api-and-protocols.md)

---

## Dashboard Previews

### Live Voice Studio (6-Agent LangGraph Trace, Waterfall, RAG Citations & Tool Audit)
![Voxora AI Live Voice Studio](docs/assets/02-voice-studio.png)

### Orders & Call Analytics (Live Order Updates, Containment, CSAT, Token Cost & Call History)
![Voxora AI Orders and Call Analytics](docs/assets/03-orders-analytics.png)

| Distributed Systems & Circuit Breakers | Security, PII Redaction & Hash-Chained Audit |
|---|---|
| ![Voxora AI Distributed Systems](docs/assets/04-distributed-systems.png) | ![Voxora AI Security and Audit](docs/assets/05-security-audit.png) |

---

## Dataset Sources

All data in this repository is **100% synthetic and privacy-safe** (zero real customer PII):

| Dataset / Corpus | Location | Size / Contents | Purpose |
|---|---|---|---|
| **E-Commerce Policy Knowledge Base** | `data/kb/` & `data/sample_documents/` | 8 structured Markdown policies (WISMO, address change, auth, returns, cancellation, billing, escalation SLA, warranty) | Grounding Hybrid RAG / Qdrant citations |
| **Synthetic Customers & Orders** | `src/voxora/storage/seed.py` & `migrations/002_seed_postgres.sql` | 2 tenants (`NovaMart Retail`, `VeloxGear Store`), 4 customers, 5 orders, tracking timelines, sample escalations | Live multi-tenant & auth-gate demos |
| **Golden Evaluation Queries** | `evals/golden_dataset.json` & `data/synthetic_customers/` | 12 labeled e-commerce queries (expected policy doc, intent, guardrail block flag, PII flag) | RAG Recall@K, MRR, intent, guardrail & PII eval |
| **STT Reference / Hypothesis Corpus** | `evals/stt_samples.json` & `data/synthetic_customers/` | 5 representative voice call reference vs. transcript pairs | Offline Word Error Rate (WER) calculation |

---

## Verified Evaluation & Test Results

All metrics below are measured directly by [`evals/run_evals.py`](./evals/run_evals.py) and [`tests/`](./tests/) (zero fabricated benchmarks):

- **Automated Test Suite:** `29 / 29 passing` (unit, integration, 9 microservices, 13 API contracts, RBAC, tenant isolation, DLQ replay, circuit breakers, memory isolation, audit tamper detection).

| # | Metric | Measured Result | How It Was Calculated |
|---|---|---|---|
| 1 | **WER (Word Error Rate)** | **3.64%** | Levenshtein word edit distance: `WER = (S + D + I) / N` across `evals/stt_samples.json`* |
| 2 | **Response Latency** | **P50 153.8 ms · P95 166.2 ms** | `time.perf_counter()` across full `VoiceSessionOrchestrator` turns; nearest-rank percentile (`ceil(p/100 * n) - 1`) |
| 3 | **Task Completion Rate** | **100.0% (4/4)** | `passed_tasks / total_tasks` verified against actual SQLite DB state (auth gate, Maya address update, Rohan escalation, injection block) |
| 4 | **RAG Retrieval Quality** | **R@1 90.0% · R@3 100.0% · MRR 0.950** | `Recall@K = hits_in_top_K / N`, `MRR = (1/N) * Σ(1/rank_i)` on `evals/golden_dataset.json` |
| 5 | **Tool Success Rate** | **100.0% (6/6)** | `ok_tool_calls / valid_authorized_calls` through real `ToolRegistry` |
| 6 | **Hallucination Rate** | **0.0% (0/16 checks)** | `unsupported_replies / checked_replies` asserting zero fabricated order IDs and zero unauthenticated data leaks |
| 7 | **Throughput** | **59.95 turns/sec · 4,189 events/sec** | `total_turns / wall_time_s` (10 concurrent sessions) and `events_drained / wall_time_s` (67 Kafka events) |
| 8 | **API Cost / Conversation** | **$0.000000 local · ~$0.000141 cloud** | `total_tokens / 1000 × rate` from persisted `token_usage` (`282.4` avg tokens/conv; `$0.0005/1K` projected estimate for Gemini) |

*\*Live microphone WER depends on acoustic SNR, accent, and Whisper model size (`tiny.en` vs. `base.en`/`small.en`).*

---

## Quickstart

### 1. Local Demo (Zero API Keys Required)

```bash
git clone https://github.com/Nemo1506/voxora-ai.git
cd voxora-ai
python -m pip install -r requirements.txt
python run.py
```

Open **`http://127.0.0.1:8080`** and use the one-click demo logins:

| Role | Store Tenant | Email | Password |
|---|---|---|---|
| **Admin** | NovaMart Retail | `admin@novamart.com` | `Admin@Voxora!` |
| **Support Lead** | NovaMart Retail | `lead@novamart.com` | `Lead@Voxora!` |
| **Voice Agent** | NovaMart Retail | `agent@novamart.com` | `Agent@Voxora!` |
| **QA Auditor** | NovaMart Retail | `audit@novamart.com` | `Audit@Voxora!` |
| **Admin** | VeloxGear Store | `ops@veloxgear.com` | `Ops@Voxora!` |

#### Demo Customers (For Live Call Authentication)

| Customer | Email | PIN / Phone Last-4 | Seeded Order | Policy Outcome |
|---|---|---|---|---|
| **Maya Sharma** | `maya.sharma@gmail.com` | `4821` / `7319` | `ORD-88421` (`processing` laptop) | Address change **allowed** |
| **Rohan Kapoor** | `rohan.kapoor@gmail.com` | `9104` / `5520` | `ORD-88109` (`shipped` laptop) | **Blocked → escalated** to `logistics-tier2` |
| **Alex Rivera** | `alex.rivera@gmail.com` | `3340` / `8844` | `ORD-87950` (`delivered` monitor) | Return / refund **eligible** |

### 2. Multi-Process Microservices Mode

```bash
python run_microservices.py
```

Starts all 9 FastAPI services simultaneously on ports `8080` and `8001`–`8008`.

### 3. Enable Online Gemini 4 Hydrogen (Optional)

Copy `.env.example` to `.env`, add a key from [Google AI Studio](https://aistudio.google.com/apikey), and restart:

```env
VOXORA_LLM_PROVIDER=gemini
GEMINI_API_KEY=your-key-here
VOXORA_TTS_PROVIDER=edge
```

### 4. Full Docker Compose Stack

```bash
docker compose up --build
```

Spins up `postgres`, `redis`, `qdrant`, `kafka`, `livekit`, `prometheus`, and all 9 Voxora AI microservices.

---

## Testing & Benchmarking

```bash
# Full unit, integration, contract & microservice suite (29 tests)
python -m unittest discover -s tests -q

# Reproducible 8-metric AI evaluation suite (CI-gated)
python evals/run_evals.py --strict

# Concurrent latency & throughput benchmark
python benchmarks/load_test.py
```

---

## Repository Structure

```text
voxora-ai/
├── backend/              # 9 microservice entrypoints, LangGraph agents, workflows & prompts
├── frontend/             # UI components, pages, dashboards, API client & audio hooks
├── src/voxora/           # Core shared engine (voice, RAG, orchestrator, services, infra, security)
├── web/                  # Served zero-build ES-module enterprise web console
├── infrastructure/       # Dockerfiles, Kafka topic init, PostgreSQL DDL/seed, Redis & Prometheus
├── migrations/           # PostgreSQL 16 schema (8 canonical tables) & demo seed SQL
├── data/                 # E-commerce policy KB, sample documents & synthetic eval datasets
├── tests/                # Unit, integration, contract, microservice & evaluation suites
├── evals/                # 8-metric evaluation harness & datasets
├── benchmarks/           # Concurrent load test runner
├── docs/                 # Research, architecture, ADRs, API spec, ERD, eval & presentation deck
├── docker-compose.yml    # Full production-style local stack
├── run.py                # Single-command launcher (API + embedded/standalone worker)
└── run_microservices.py  # All-9-microservices launcher
```

---

## Documentation

- [Research, Requirements & Use-Case Diagram](./docs/01-research-and-problem-statement.md)
- [System Architecture & Diagrams](./docs/02-architecture.md)
- [Architecture Decision Records (ADRs)](./docs/03-adr/)
- [REST API & WebSocket Protocol Spec](./docs/04-api-and-protocols.md)
- [Security, Threat Model & Compliance](./docs/05-security-and-compliance.md)
- [Deployment & SRE Runbooks](./docs/06-deployment-and-runbooks.md)
- [Live Demo Script & Interview Guide](./docs/07-live-demo-and-interview-guide.md)
- [PostgreSQL Database Design & ERD](./docs/08-database-design.md)
- [8-Metric Evaluation Framework](./docs/09-evaluation-framework.md)
- [12-Slide Final Presentation Deck](./docs/10-final-presentation-deck.md)

---

## Polyglot Persistence

| Store | Role | Local Default | Production |
|---|---|---|---|
| **PostgreSQL** | System of record (`users`, `customers`, `conversations`, `messages`, `orders`, `support_tickets`, `agent_actions`, `analytics`) | SQLite WAL + canonical views | `DATABASE_URL` (`migrations/001_init_postgres.sql`) |
| **Qdrant** | Policy & uploaded document embeddings (`voxora_policies`) | Embedded Hybrid BM25 + TF-IDF + RRF | `QDRANT_URL` |
| **Redis** | Ephemeral session state & TTL cache | In-memory TTL cache | `REDIS_URL` |
| **Apache Kafka** | Async events (`conversation.*`, `transcription.*`, `intent.*`, `order.updated`, `analytics.generated`) | Durable SQLite-WAL topic broker | `KAFKA_BOOTSTRAP_SERVERS` |

---

## License

Licensed under the [MIT License](./LICENSE).

# Phase 1 — Research & Requirement Analysis · Voxora AI

## 1. Project Abstract

**Voxora AI** is a multi-tenant, enterprise **Autonomous Voice Intelligence Platform** initially deployed for **E-Commerce Customer Support**. Unlike rigid IVR trees or unauthenticated text chatbots, Voxora AI conducts full-duplex natural voice conversations (`VAD → STT → LangGraph 6-Agent Orchestrator → Qdrant/Hybrid RAG → Authorized Domain Services → Clause-Streamed TTS`), authenticates callers before exposing order records, enforces fulfillment policies deterministically, escalates complex cases with warm-transfer packets, emits event-driven Kafka telemetry, and generates post-call analytics and cost reports.

## 2. Problem Statement

E-commerce businesses handle hundreds to thousands of repetitive inbound calls daily ("Where is my laptop?", "Change my delivery address", "Refund my damaged monitor").
- **Human support teams** face queue spikes, high cost-per-call, and burnout.
- **Traditional IVR systems** lock customers into rigid keypress menus with high abandonment rates.
- **Generic LLM chatbots** lack real-time voice barge-in, mandatory caller authentication, policy-enforced tool execution, auditability, and fault tolerance.

## 3. Target Customers

- **Primary:** Direct-to-consumer (D2C) & enterprise e-commerce retailers handling high WISMO (Where Is My Order), delivery change, return, and billing call volumes.
- **Personas:**
  1. **End Customer:** Expects fast, polite, hands-free resolution without repeating details.
  2. **Tier-2 Logistics / Care Specialist:** Receives warm-transfer packets with verified identity, order state, policy checks, and summary.
  3. **Support Operations Manager:** Monitors containment rate, CSAT, sentiment, latency P50/P95/P99, and AI token/cost reports.
  4. **Security & Compliance Auditor:** Inspects PII-redacted transcripts, RBAC logs, and SHA-256 hash-chained audit records.

## 4. What Voxora AI Can Do vs. Authentication & Escalation Rules

| Capability | Requires Customer Auth? | Policy / Escalation Trigger |
|---|---|---|
| Answer general shipping, return & warranty policies (RAG) | No | Cite source document (`order-tracking-wismo`, `returns-refunds-warranty`, etc.) |
| Retrieve order status & carrier tracking timeline | **Yes** (Email + 4-digit PIN / phone last-4) | Hard-blocked by `ToolRegistry` if unverified |
| Check & update delivery address (`processing` / `packed`) | **Yes** | Free update; high-value orders (`≥ $1,000`) audited |
| Change delivery address (`shipped` / `out_for_delivery`) | **Yes** | **Blocked** → auto-escalate carrier intercept to `logistics-tier2` |
| Cancel order (`processing` only) | **Yes** | Blocked once `packed`/`shipped` |
| Initiate return/refund (`delivered` only) | **Yes** | Creates RMA & logs refund SLA |
| Billing disputes, fraud claims, angry callers, explicit human request | Optional / Recommended | Warm-transfer escalation to specialist queue |

## 5. Why Voxora AI Is Different From a Normal Chatbot

| Dimension | Normal Chatbot | Voxora AI |
|---|---|---|
| Modality | Turn-based text | Full-duplex voice with VAD & epoch barge-in |
| Architecture | Single prompt → LLM | **6-Agent LangGraph** DAG with routing, retries & state |
| Security | Trust-me prompt | Hard `requires_customer_auth` gate, PII redaction & SHA-256 audit chain |
| Knowledge | Unbounded generation | PDF/DOCX/MD Hybrid RAG + Qdrant with section citations |
| Reliability | Fails on API error | Circuit breakers, Kafka events, idempotent consumers, DLQ replay |
| Business Analytics | Raw chat log | Post-call QA, sentiment, CSAT prediction, containment & cost reports |

## 6. Functional Requirements (FR)

- **FR-01:** Multi-tenant staff authentication (JWT bearer + API key) with RBAC (`viewer`, `agent`, `supervisor`, `admin`).
- **FR-02:** Full-duplex voice streaming (`PCM16` WebSocket + LiveKit WebRTC JWT token minting), VAD, STT, TTS, and barge-in interruption.
- **FR-03:** In-call customer authentication (`email + 4-digit PIN / phone last-4`) before accessing account/order records.
- **FR-04:** CRUD APIs for customers, orders, tracking timelines, support tickets, and post-call analytics reports.
- **FR-05:** Multi-agent LangGraph orchestration across 6 specialized agents (`Intent`, `Knowledge`, `Order Management`, `Customer Support`, `Security/Policy`, `Response`).
- **FR-06:** Document ingestion for `.pdf`, `.docx`, `.md`, and `.txt` into Qdrant/Hybrid RAG with source citations.
- **FR-07:** Asynchronous event-driven processing for `conversation.started`, `transcription.completed`, `intent.detected`, `order.updated`, `conversation.completed`, and `analytics.generated`.
- **FR-08:** Real-time dashboard displaying live call, transcript, customer auth, order table, call history, sentiment, latency, escalation status, and token/cost reports.

## 7. Non-Functional Requirements (NFR)

- **NFR-01 (Latency):** E2E turn latency `< 1,500 ms` P95 (local engine `< 350 ms`).
- **NFR-02 (Security):** Tenant isolation on every query; PII/PIN redaction pre-persistence; tamper-evident SHA-256 audit log.
- **NFR-03 (Resilience):** Circuit breakers (`CLOSED/OPEN/HALF_OPEN`), retry with exponential backoff + jitter, idempotent event consumers, DLQ replay.
- **NFR-04 (Observability):** OpenTelemetry trace spans, Prometheus `/metrics`, structured JSON logging with `trace_id`.
- **NFR-05 (Scalability):** Stateless API pods + Redis session cache + Kafka-partitioned workers + Qdrant + PostgreSQL.

## 8. Use-Case Diagram

```mermaid
flowchart LR
    Customer(["Customer"])
    Agent(["Support Specialist"])
    Manager(["Ops / QA Manager"])
    Auditor(["Compliance Auditor"])

    subgraph Voxora["Voxora AI Platform"]
        UC1(("Track Order (WISMO)"))
        UC2(("Authenticate Identity"))
        UC3(("Update Delivery Address"))
        UC4(("Request Return / Cancel"))
        UC5(("Ask Policy Question (RAG)"))
        UC6(("Warm-Transfer Escalation"))
        UC7(("View Analytics & Cost Reports"))
        UC8(("Verify Audit Hash Chain"))
        UC9(("Upload PDF/DOCX Policies"))
    end

    Customer --> UC1
    Customer --> UC2
    Customer --> UC3
    Customer --> UC4
    Customer --> UC5
    UC1 -.->|"includes"| UC2
    UC3 -.->|"includes"| UC2
    UC3 -.->|"if shipped"| UC6
    Agent --> UC6
    Manager --> UC7
    Manager --> UC9
    Auditor --> UC8
```

# Security, Privacy & Compliance — Voxora AI

## 1. STRIDE Threat Model

| Threat | Vector | Mitigation Implemented |
|---|---|---|
| **Spoofing** | Forged session/tenant access | HMAC-SHA256 signed bearer tokens (`hmac.compare_digest`), scoped API keys, WS auth handshake validation |
| **Tampering** | Altering audit trail in DB | Append-only SHA-256 hash-chained audit ledger (`prev_hash → entry_hash`) with live `/api/v1/audit/verify` check |
| **Repudiation** | Disputed MFA reset / ticket escalation | Every tool call logs `actor`, `tenant_id`, `idempotency_key`, `risk_tier`, `outcome`, and `entry_hash` |
| **Information Disclosure** | Passwords/API keys/emails leaked in logs | `security/pii.py` redacts passwords, bearer/API tokens, SSNs, cards, phone numbers, and emails pre-persistence |
| **Denial of Service** | Audio flood / LLM cost spike | Per-tenant token-bucket rate limiter, bounded WS queues, max utterance duration, provider circuit breakers |
| **Elevation of Privilege** | Prompt injection invoking destructive tool | `security/guardrails.py` scores injection risk + enforces RBAC & high-risk confirmation gates (`approval_token` / escalation) |

---

## 2. RBAC Matrix

| Action | `viewer` | `agent` | `supervisor` | `admin` |
|---|---|---|---|---|
| View sessions & tickets | Yes | Yes | Yes | Yes |
| Run live voice copilot & create tickets | No | Yes | Yes | Yes |
| Execute `low`/`medium` runbook tools | No | Yes | Yes | Yes |
| Approve `high`-risk account unlock/MFA reset | No | Escalates | Yes | Yes |
| Ingest KB runbooks & verify audit chain | No | No | Yes | Yes |
| Switch providers, inject faults, replay DLQ | No | No | No | Yes |

---

## 3. Tool Risk Tiers

- **`low` (Auto-execute):** `search_knowledge_base`, `check_service_status`, `lookup_employee_device`, `run_diagnostic_runbook`
- **`medium` (Auto-execute + Idempotency + Audit):** `create_incident_ticket`, `escalate_to_human_agent`
- **`high` (Approval-gated):** `reset_mfa_or_unlock_account` — requires explicit confirmation / `approval_token` or supervisor role; otherwise converts to a warm-transfer escalation packet.

---

## 4. PII Redaction Categories

- API keys / secrets (`sk-...`, `AKIA...`, `AIza...`, `Bearer ...`) → `[REDACTED_SECRET]`
- Spoken/typed password disclosures (`password is ...`, `my pwd: ...`) → `[REDACTED_PASSWORD]`
- Credit card numbers (13–19 digits with Luhn-friendly grouping) → `[REDACTED_CARD]`
- Social Security Numbers (`XXX-XX-XXXX`) → `[REDACTED_SSN]`
- Phone numbers → `[REDACTED_PHONE]`
- Email addresses (optional toggle for operational lookup vs persisted logs) → `[REDACTED_EMAIL]`

---

## 5. Production Hardening Checklist

- Rotate `AEGIS_SECRET_KEY` via cloud secrets manager (never commit `.env`).
- Terminate TLS 1.3 at Ingress/Envoy (enforce `wss://` and `https://`).
- Swap SQLite for PostgreSQL with Row-Level Security (RLS) on `tenant_id`.
- Enable OTLP exporter to Grafana Tempo / Jaeger / Datadog.
- Pin container images by digest and run containers as non-root UID 10001.

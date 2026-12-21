# ADR-005: Tamper-Evident Hash-Chained Audit Log & PII Redaction

- **Status:** Accepted
- **Date:** 2026-12-21
- **Context:** IT helpdesk transcripts routinely include employee emails, phone numbers, API tokens, passwords spoken aloud, and privileged actions (MFA resets, account unlocks). Enterprise compliance (SOC 2 / ISO 27001) requires proving that audit trails have not been altered retroactively.

## Decision

1. **Ingress & Persistence PII Redaction (`security/pii.py`):** Detect and mask secrets, API keys, passwords, credit card numbers, SSNs, phone numbers, and optional emails/IPs before persisting transcripts, traces, or audit payloads.
2. **Hash-Chained Audit Log (`security/audit.py`):** Every audit record computes:
   `entry_hash = SHA256(prev_hash || canonical_json(tenant_id, actor, action, resource, risk_tier, outcome, timestamp, details))`
   forming an append-only cryptographic ledger starting from a deterministic genesis hash. The platform exposes `GET /api/v1/audit/verify` to recompute and validate the entire chain on demand.

## Consequences

- **Positive:** Any out-of-band SQL mutation, deletion, or reordering of an audit row is immediately detected with the exact broken sequence ID.
- **Negative:** Hash-chaining requires serialized writes per tenant (easily satisfied via SQLite WAL transaction locking / Postgres advisory locks at enterprise helpdesk audit rates).

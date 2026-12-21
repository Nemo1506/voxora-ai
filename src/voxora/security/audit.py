"""Tamper-evident SHA-256 hash-chained enterprise audit ledger."""

from __future__ import annotations

import hashlib
import uuid
from typing import Any

from voxora.domain.models import utc_now_iso
from voxora.storage.database import Database, json_dumps

GENESIS_HASH = "0" * 64


def compute_entry_hash(
    *,
    prev_hash: str,
    audit_id: str,
    tenant_id: str,
    actor: str,
    action: str,
    resource: str,
    risk_tier: str,
    outcome: str,
    details_json: str,
    created_at: str,
) -> str:
    canonical = "|".join(
        [prev_hash, audit_id, tenant_id, actor, action, resource, risk_tier, outcome, details_json, created_at]
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class AuditLogger:
    def __init__(self, db: Database) -> None:
        self.db = db

    def append(
        self,
        *,
        tenant_id: str,
        actor: str,
        action: str,
        resource: str,
        risk_tier: str = "low",
        outcome: str = "allowed",
        details: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        audit_id = f"aud-{uuid.uuid4().hex[:12]}"
        created_at = utc_now_iso()
        details_json = json_dumps(details or {})
        with self.db.connection() as conn:
            last = conn.execute("SELECT entry_hash FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
            prev_hash = last["entry_hash"] if last else GENESIS_HASH
            entry_hash = compute_entry_hash(
                prev_hash=prev_hash,
                audit_id=audit_id,
                tenant_id=tenant_id,
                actor=actor,
                action=action,
                resource=resource,
                risk_tier=risk_tier,
                outcome=outcome,
                details_json=details_json,
                created_at=created_at,
            )
            conn.execute(
                """
                INSERT INTO audit_log (
                    audit_id, tenant_id, actor, action, resource, risk_tier,
                    outcome, details_json, prev_hash, entry_hash, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    audit_id,
                    tenant_id,
                    actor,
                    action,
                    resource,
                    risk_tier,
                    outcome,
                    details_json,
                    prev_hash,
                    entry_hash,
                    created_at,
                ),
            )
        return {
            "audit_id": audit_id,
            "prev_hash": prev_hash,
            "entry_hash": entry_hash,
            "created_at": created_at,
        }

    def query(self, tenant_id: str, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.db.fetch_all(
            """
            SELECT seq, audit_id, tenant_id, actor, action, resource, risk_tier,
                   outcome, details_json, prev_hash, entry_hash, created_at
            FROM audit_log
            WHERE tenant_id = ?
            ORDER BY seq DESC
            LIMIT ?
            """,
            (tenant_id, limit),
        )
        return rows

    def verify_chain(self) -> dict[str, Any]:
        """Recompute SHA-256 chain from genesis to detect any mutation or deletion."""
        rows = self.db.fetch_all(
            """
            SELECT seq, audit_id, tenant_id, actor, action, resource, risk_tier,
                   outcome, details_json, prev_hash, entry_hash, created_at
            FROM audit_log
            ORDER BY seq ASC
            """
        )
        expected_prev = GENESIS_HASH
        for row in rows:
            if row["prev_hash"] != expected_prev:
                return {
                    "valid": False,
                    "entries_checked": len(rows),
                    "broken_at_seq": row["seq"],
                    "broken_audit_id": row["audit_id"],
                    "reason": "prev_hash mismatch (row deleted or reordered)",
                }
            recomputed = compute_entry_hash(
                prev_hash=row["prev_hash"],
                audit_id=row["audit_id"],
                tenant_id=row["tenant_id"],
                actor=row["actor"],
                action=row["action"],
                resource=row["resource"],
                risk_tier=row["risk_tier"],
                outcome=row["outcome"],
                details_json=row["details_json"],
                created_at=row["created_at"],
            )
            if recomputed != row["entry_hash"]:
                return {
                    "valid": False,
                    "entries_checked": len(rows),
                    "broken_at_seq": row["seq"],
                    "broken_audit_id": row["audit_id"],
                    "reason": "entry_hash mismatch (row content tampered)",
                }
            expected_prev = row["entry_hash"]
        return {
            "valid": True,
            "entries_checked": len(rows),
            "head_hash": expected_prev,
            "genesis_hash": GENESIS_HASH,
        }

"""Support Service — support ticket creation & warm-transfer human escalations."""

from __future__ import annotations

from typing import Any

from voxora.domain.models import utc_now_iso
from voxora.storage.database import Database, json_dumps
from voxora.tools.registry import new_ticket_id


class SupportService:
    QUEUE_MAP = {
        "shipping": "logistics-tier2",
        "returns": "returns-desk",
        "billing": "billing-care",
        "fraud": "fraud-specialist",
        "security": "fraud-specialist",
    }

    def __init__(self, db: Database) -> None:
        self.db = db

    def create_ticket(
        self,
        *,
        tenant_id: str,
        session_id: str | None,
        title: str,
        description: str,
        severity: str,
        category: str,
        caller_email: str,
        kb_refs: list[str],
    ) -> dict[str, Any]:
        ticket_id = new_ticket_id()
        now = utc_now_iso()
        queue = self.QUEUE_MAP.get(category.lower(), "customer-care")
        self.db.execute(
            """
            INSERT INTO tickets (
                ticket_id, tenant_id, session_id, title, description, severity, category,
                status, caller_email, assigned_queue, kb_refs_json, rca_draft,
                handoff_packet_json, idempotency_key, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, '', '{}', NULL, ?, ?)
            """,
            (ticket_id, tenant_id, session_id, title, description, severity, category.lower(), caller_email, queue, json_dumps(kb_refs), now, now),
        )
        return {"ticket_id": ticket_id, "severity": severity, "category": category.lower(), "assigned_queue": queue, "status": "open"}

    def escalate(
        self,
        *,
        tenant_id: str,
        session_id: str,
        caller_email: str,
        customer_id: str | None,
        queue: str,
        reason: str,
        summary: str,
        severity: str,
        order_id: str | None = None,
    ) -> dict[str, Any]:
        ticket_id = new_ticket_id()
        now = utc_now_iso()
        packet = {
            "escalated_from_session": session_id,
            "customer_authenticated": bool(customer_id),
            "customer_id": customer_id,
            "order_id": order_id,
            "queue": queue,
            "reason": reason,
            "warm_transfer_summary": summary,
            "timestamp": now,
        }
        self.db.execute(
            """
            INSERT INTO tickets (
                ticket_id, tenant_id, session_id, title, description, severity, category,
                status, caller_email, assigned_queue, kb_refs_json, rca_draft,
                handoff_packet_json, idempotency_key, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'escalation', 'escalated', ?, ?, '[]', '', ?, NULL, ?, ?)
            """,
            (ticket_id, tenant_id, session_id, f"[HANDOFF] {queue}: {reason[:78]}", summary, severity, caller_email, queue, json_dumps(packet), now, now),
        )
        return {"ticket_id": ticket_id, "status": "escalated", "queue": queue, "handoff_packet": packet}

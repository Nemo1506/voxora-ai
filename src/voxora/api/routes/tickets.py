"""Incident ticket queue routes (tenant-isolated)."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query

from voxora.api.deps import AppContainer, get_container, get_current_user, require_role
from voxora.api.schemas import CreateTicketRequest, UpdateTicketRequest
from voxora.domain.exceptions import NotFoundError
from voxora.domain.models import AuthenticatedUser, Role, utc_now_iso
from voxora.observability.tracing import new_trace_id
from voxora.storage.database import json_dumps
from voxora.tools.registry import new_ticket_id

router = APIRouter(prefix="/api/v1/tickets", tags=["tickets"])


def _hydrate_ticket(row: dict) -> dict:
    try:
        row["kb_refs"] = json.loads(row.get("kb_refs_json") or "[]")
    except json.JSONDecodeError:
        row["kb_refs"] = []
    try:
        row["handoff_packet"] = json.loads(row.get("handoff_packet_json") or "{}")
    except json.JSONDecodeError:
        row["handoff_packet"] = {}
    return row


@router.get("")
def list_tickets(
    status: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    sql = "SELECT * FROM tickets WHERE tenant_id = ?"
    params: list[str] = [user.tenant_id]
    if status:
        sql += " AND status = ?"
        params.append(status)
    if severity:
        sql += " AND severity = ?"
        params.append(severity)
    sql += " ORDER BY updated_at DESC LIMIT 100"
    rows = [_hydrate_ticket(r) for r in container.db.fetch_all(sql, tuple(params))]
    return {"tickets": rows}


@router.post("")
def create_ticket(
    req: CreateTicketRequest,
    user: AuthenticatedUser = Depends(require_role(Role.AGENT)),
    container: AppContainer = Depends(get_container),
) -> dict:
    tid = new_ticket_id()
    now = utc_now_iso()
    trace_id = new_trace_id()
    container.db.execute(
        """
        INSERT INTO tickets (
            ticket_id, tenant_id, session_id, title, description, severity, category,
            status, caller_email, assigned_queue, kb_refs_json, rca_draft,
            handoff_packet_json, idempotency_key, created_at, updated_at
        ) VALUES (?, ?, NULL, ?, ?, ?, ?, 'open', ?, 'tier1-helpdesk', ?, '', '{}', NULL, ?, ?)
        """,
        (tid, user.tenant_id, req.title, req.description, req.severity, req.category, req.caller_email or user.email, json_dumps(req.kb_refs), now, now),
    )
    container.event_bus.publish("ticket.created", user.tenant_id, trace_id, {"ticket_id": tid, "severity": req.severity, "category": req.category, "title": req.title})
    container.audit.append(tenant_id=user.tenant_id, actor=user.email, action="ticket.create", resource=tid, risk_tier="medium", outcome="allowed", details={"severity": req.severity})
    row = container.db.fetch_one("SELECT * FROM tickets WHERE ticket_id = ? AND tenant_id = ?", (tid, user.tenant_id))
    return {"ticket": _hydrate_ticket(row)} if row else {"ticket_id": tid}


@router.patch("/{ticket_id}")
def update_ticket(
    ticket_id: str,
    req: UpdateTicketRequest,
    user: AuthenticatedUser = Depends(require_role(Role.AGENT)),
    container: AppContainer = Depends(get_container),
) -> dict:
    row = container.db.fetch_one("SELECT * FROM tickets WHERE ticket_id = ? AND tenant_id = ?", (ticket_id, user.tenant_id))
    if not row:
        raise NotFoundError(f"Ticket '{ticket_id}' not found.")
    new_status = req.status or row["status"]
    new_queue = req.assigned_queue or row["assigned_queue"]
    new_rca = req.rca_draft if req.rca_draft is not None else row["rca_draft"]
    container.db.execute(
        "UPDATE tickets SET status = ?, assigned_queue = ?, rca_draft = ?, updated_at = ? WHERE ticket_id = ? AND tenant_id = ?",
        (new_status, new_queue, new_rca, utc_now_iso(), ticket_id, user.tenant_id),
    )
    container.audit.append(
        tenant_id=user.tenant_id,
        actor=user.email,
        action="ticket.update",
        resource=ticket_id,
        risk_tier="low",
        outcome="allowed",
        details={"status": new_status, "queue": new_queue},
    )
    updated = container.db.fetch_one("SELECT * FROM tickets WHERE ticket_id = ? AND tenant_id = ?", (ticket_id, user.tenant_id))
    return {"ticket": _hydrate_ticket(updated)} if updated else {"ticket_id": ticket_id}

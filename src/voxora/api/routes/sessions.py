"""Voice sessions CRUD and post-call finalization routes."""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends

from voxora.api.deps import AppContainer, get_container, get_current_user, require_role
from voxora.api.schemas import CreateSessionRequest
from voxora.domain.exceptions import NotFoundError
from voxora.domain.models import AuthenticatedUser, Role, utc_now_iso
from voxora.observability.tracing import new_trace_id

router = APIRouter(prefix="/api/v1/sessions", tags=["sessions"])


@router.get("")
def list_sessions(
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    rows = container.db.fetch_all(
        """
        SELECT session_id, caller_email, status, channel, qa_score, sentiment,
               escalation_risk, summary, turn_count, barge_in_count, started_at, ended_at
        FROM voice_sessions
        WHERE tenant_id = ?
        ORDER BY started_at DESC
        LIMIT 50
        """,
        (user.tenant_id,),
    )
    return {"sessions": rows}


@router.post("")
def create_session(
    req: CreateSessionRequest,
    user: AuthenticatedUser = Depends(require_role(Role.AGENT)),
    container: AppContainer = Depends(get_container),
) -> dict:
    session_id = f"ses-{uuid.uuid4().hex[:10]}"
    now = utc_now_iso()
    caller = req.caller_email or user.email
    container.db.execute(
        """
        INSERT INTO voice_sessions (
            session_id, tenant_id, caller_email, created_by, status, channel,
            turn_count, barge_in_count, started_at, metadata_json
        ) VALUES (?, ?, ?, ?, 'active', ?, 0, 0, ?, '{}')
        """,
        (session_id, user.tenant_id, caller, user.email, req.channel, now),
    )
    return {"session_id": session_id, "tenant_id": user.tenant_id, "caller_email": caller, "started_at": now}


@router.get("/{session_id}")
def get_session(
    session_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    row = container.db.fetch_one(
        "SELECT * FROM voice_sessions WHERE session_id = ? AND tenant_id = ?",
        (session_id, user.tenant_id),
    )
    if not row:
        raise NotFoundError(f"Session '{session_id}' not found.")
    turns = container.db.fetch_all(
        "SELECT * FROM session_turns WHERE session_id = ? AND tenant_id = ? ORDER BY created_at ASC",
        (session_id, user.tenant_id),
    )
    for t in turns:
        for col in ("citations_json", "tool_calls_json", "waterfall_json", "guardrail_flags_json"):
            try:
                t[col.replace("_json", "")] = json.loads(t[col]) if t[col] else None
            except json.JSONDecodeError:
                t[col.replace("_json", "")] = None
    return {"session": row, "turns": turns}


@router.post("/{session_id}/end")
def end_session(
    session_id: str,
    user: AuthenticatedUser = Depends(require_role(Role.AGENT)),
    container: AppContainer = Depends(get_container),
) -> dict:
    row = container.db.fetch_one(
        "SELECT session_id FROM voice_sessions WHERE session_id = ? AND tenant_id = ?",
        (session_id, user.tenant_id),
    )
    if not row:
        raise NotFoundError(f"Session '{session_id}' not found.")
    now = utc_now_iso()
    container.db.execute(
        "UPDATE voice_sessions SET status = 'completed', ended_at = ? WHERE session_id = ? AND tenant_id = ?",
        (now, session_id, user.tenant_id),
    )
    event_id = container.event_bus.publish(
        "conversation.completed",
        user.tenant_id,
        new_trace_id(),
        {"session_id": session_id, "ended_at": now},
    )
    return {"session_id": session_id, "status": "completed", "event_id": event_id}

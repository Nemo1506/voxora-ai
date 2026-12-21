"""Exact Voxora AI REST API contracts matching the platform specification."""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field

from voxora.api.deps import AppContainer, get_container, get_current_user, require_role
from voxora.api.routes.kb import upload_kb_document
from voxora.api.routes.orders import list_analytics_reports, usage_and_cost_report
from voxora.api.routes.sessions import end_session, get_session
from voxora.api.schemas import KBSearchRequest
from voxora.domain.exceptions import NotFoundError, ValidationError
from voxora.domain.models import AuthenticatedUser, Role, utc_now_iso
from voxora.observability.tracing import new_trace_id
from voxora.voice.pipeline import VoiceSessionOrchestrator

router = APIRouter(prefix="/api/v1", tags=["contracts"])


class StartConversationRequest(BaseModel):
    caller_email: str | None = None
    channel: str = Field(default="web-voice")


class ConversationMessageRequest(BaseModel):
    conversation_id: str = Field(..., min_length=3)
    text: str = Field(..., min_length=1, max_length=2000)


class UpdateOrderAddressRequest(BaseModel):
    new_address: str = Field(..., min_length=8, max_length=240)
    customer_id: str | None = None


# ── Conversations ────────────────────────────────────────────────────────────

@router.post("/conversations/start", status_code=201)
def start_conversation(
    req: StartConversationRequest,
    user: AuthenticatedUser = Depends(require_role(Role.AGENT)),
    container: AppContainer = Depends(get_container),
) -> dict:
    cid = f"ses-{uuid.uuid4().hex[:10]}"
    now = utc_now_iso()
    caller = req.caller_email or user.email
    container.db.execute(
        """
        INSERT INTO voice_sessions (
            session_id, tenant_id, caller_email, created_by, status, channel,
            turn_count, barge_in_count, started_at, metadata_json
        ) VALUES (?, ?, ?, ?, 'active', ?, 0, 0, ?, '{}')
        """,
        (cid, user.tenant_id, caller, user.email, req.channel, now),
    )
    container.event_bus.publish("conversation.started", user.tenant_id, new_trace_id(), {"session_id": cid, "channel": req.channel})
    container.audit.append(tenant_id=user.tenant_id, actor=user.email, action="conversation.start", resource=cid, risk_tier="low", outcome="allowed")
    return {"conversation_id": cid, "tenant_id": user.tenant_id, "caller_email": caller, "started_at": now}


@router.post("/conversations/message")
async def send_conversation_message(
    req: ConversationMessageRequest,
    user: AuthenticatedUser = Depends(require_role(Role.AGENT)),
    container: AppContainer = Depends(get_container),
) -> dict:
    events: list[dict] = []

    async def collect_json(payload: dict) -> None:
        events.append(payload)

    async def noop_bytes(_: bytes) -> None:
        return None

    orch = VoiceSessionOrchestrator(
        session_id=req.conversation_id,
        user=user,
        db=container.db,
        audit=container.audit,
        retriever=container.retriever,
        tools=container.tools,
        providers=container.providers,
        event_bus=container.event_bus,
        emit_json=collect_json,
        emit_bytes=noop_bytes,
        redact_pii_enabled=container.settings.redact_pii_default,
        speak_enabled=False,
        orchestrator=container.orchestrator,
        session_cache=container.session_cache,
    )
    await (await orch.start_text_turn(req.text))

    reply = next((e["redacted_text"] for e in reversed(events) if e.get("type") == "llm.final"), "")
    trace = next((e for e in events if e.get("type") == "orchestrator.trace"), {})
    citations = next((e.get("hits", []) for e in events if e.get("type") == "rag.citations"), [])
    tools = [e for e in events if e.get("type") == "tool.result"]
    metrics_ev = next((e for e in events if e.get("type") == "turn.metrics"), {})
    return {
        "conversation_id": req.conversation_id,
        "reply": reply,
        "intent": trace.get("intent"),
        "customer_verified": bool(orch.session_state.get("verified_customer_id")),
        "orchestrator_trace": trace.get("nodes", []),
        "citations": citations,
        "tool_results": tools,
        "metrics": metrics_ev,
    }


@router.get("/conversations/{conversation_id}")
def get_conversation(
    conversation_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    return get_session(conversation_id, user=user, container=container)


@router.post("/conversations/{conversation_id}/end")
def end_conversation(
    conversation_id: str,
    user: AuthenticatedUser = Depends(require_role(Role.AGENT)),
    container: AppContainer = Depends(get_container),
) -> dict:
    return end_session(conversation_id, user=user, container=container)


# ── Customers & Orders ───────────────────────────────────────────────────────

@router.get("/customers/{customer_id}")
def get_customer(
    customer_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    row = container.db.fetch_one(
        """
        SELECT customer_id, email, full_name, phone_last4, loyalty_tier, default_address, created_at
        FROM customers WHERE tenant_id = ? AND customer_id = ?
        """,
        (user.tenant_id, customer_id),
    )
    if not row:
        raise NotFoundError(f"Customer '{customer_id}' not found.")
    orders = container.order_service.get_customer_orders(user.tenant_id, customer_id)
    return {"customer": row, "orders_count": len(orders), "orders": orders}


@router.get("/orders/{order_id}")
def get_order_by_id(
    order_id: str,
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    oid = order_id.upper()
    row = container.db.fetch_one(
        """
        SELECT o.order_id, o.customer_id, c.full_name AS customer_name, c.email AS customer_email,
               o.product_name, o.category, o.quantity, o.amount_usd, o.status,
               o.carrier, o.tracking_number, o.estimated_delivery, o.shipping_address, o.ordered_at, o.updated_at
        FROM orders o JOIN customers c ON c.customer_id = o.customer_id
        WHERE o.tenant_id = ? AND o.order_id = ?
        """,
        (user.tenant_id, oid),
    )
    if not row:
        raise NotFoundError(f"Order '{oid}' not found.")
    row["address_change_allowed"] = row["status"] in {"processing", "packed"}
    row["timeline"] = container.db.fetch_all(
        "SELECT checkpoint, location, event_ts FROM order_events WHERE order_id = ? AND tenant_id = ? ORDER BY id ASC",
        (oid, user.tenant_id),
    )
    return {"order": row}


@router.patch("/orders/{order_id}/address")
def patch_order_address(
    order_id: str,
    req: UpdateOrderAddressRequest,
    user: AuthenticatedUser = Depends(require_role(Role.AGENT)),
    container: AppContainer = Depends(get_container),
) -> dict:
    oid = order_id.upper()
    order_row = container.db.fetch_one(
        "SELECT customer_id FROM orders WHERE tenant_id = ? AND order_id = ?",
        (user.tenant_id, oid),
    )
    if not order_row:
        raise NotFoundError(f"Order '{oid}' not found.")
    cid = req.customer_id or order_row["customer_id"]
    if cid != order_row["customer_id"]:
        raise ValidationError("customer_id does not match the owner of this order.", status_code=403, code="ownership_mismatch")

    result = container.order_service.update_delivery_address(user.tenant_id, cid, oid, req.new_address)
    outcome = "allowed" if result.get("allowed") else "policy_blocked"
    audit_res = container.audit.append(
        tenant_id=user.tenant_id,
        actor=user.email,
        action="order.update_address",
        resource=oid,
        risk_tier="high",
        outcome=outcome,
        details={"new_address": req.new_address, "allowed": result.get("allowed")},
    )
    if result.get("allowed"):
        container.event_bus.publish("order.updated", user.tenant_id, new_trace_id(), {"order_id": oid, "action": "address_change"})
    return {**result, "audit_hash": audit_res["entry_hash"]}


# ── Knowledge Base ───────────────────────────────────────────────────────────

@router.post("/knowledge/upload")
async def knowledge_upload(
    file: UploadFile = File(...),
    category: str = Form(default="policy"),
    tags: str = Form(default=""),
    user: AuthenticatedUser = Depends(require_role(Role.SUPERVISOR)),
    container: AppContainer = Depends(get_container),
) -> dict:
    return await upload_kb_document(file=file, category=category, tags=tags, user=user, container=container)


@router.post("/knowledge/query")
def knowledge_query(
    req: KBSearchRequest,
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    import time

    t0 = time.perf_counter()
    hits = container.retriever.search(req.query, top_k=req.top_k, tenant_id=user.tenant_id, category=req.category)
    return {
        "query": req.query,
        "latency_ms": round((time.perf_counter() - t0) * 1000.0, 3),
        "vector_backend": container.vector_store.backend_name,
        "citations": [h.to_dict() for h in hits],
    }


# ── Analytics ────────────────────────────────────────────────────────────────

@router.get("/analytics/overview")
def analytics_overview(
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    rpts = list_analytics_reports(user=user, container=container)
    usage = usage_and_cost_report(user=user, container=container)
    return {
        "kpis": rpts["kpis"],
        "usage": usage["usage"],
        "sentiment_breakdown": usage["sentiment_breakdown"],
    }


@router.get("/analytics/conversations")
def analytics_conversations(
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    rpts = list_analytics_reports(user=user, container=container)
    usage = usage_and_cost_report(user=user, container=container)
    return {"reports": rpts["reports"], "call_history": usage["call_history"]}

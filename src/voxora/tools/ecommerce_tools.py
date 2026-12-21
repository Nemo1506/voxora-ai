"""Stateful E-Commerce Customer Support tools for Voxora AI."""

from __future__ import annotations

import hmac
import uuid
from typing import Any, Callable

from pydantic import BaseModel, Field

from voxora.domain.models import RiskTier, Role, utc_now_iso
from voxora.rag.hybrid_retriever import HybridRetriever
from voxora.storage.database import json_dumps
from voxora.storage.seed import hash_password
from voxora.tools.registry import ToolContext, ToolRegistry, ToolSpec, new_ticket_id

ADDRESS_CHANGE_ALLOWED = {"processing", "packed"}
CANCEL_ALLOWED = {"processing"}
RETURN_ALLOWED = {"delivered"}


class SearchKBArgs(BaseModel):
    query: str = Field(..., min_length=2)
    top_k: int = Field(default=3, ge=1, le=8)


class AuthCustomerArgs(BaseModel):
    email: str = Field(..., min_length=3)
    verification_code: str = Field(..., min_length=4, max_length=8, description="4-digit account PIN or last 4 digits of phone")


class GetOrdersArgs(BaseModel):
    category_filter: str | None = Field(default=None, description="Optional category e.g. laptop, monitor")


class CheckOrderPolicyArgs(BaseModel):
    order_id: str = Field(..., min_length=4)


class UpdateAddressArgs(BaseModel):
    order_id: str = Field(..., min_length=4)
    new_address: str = Field(..., min_length=8, max_length=240)


class InitiateReturnArgs(BaseModel):
    order_id: str = Field(..., min_length=4)
    reason: str = Field(..., min_length=3)


class CancelOrderArgs(BaseModel):
    order_id: str = Field(..., min_length=4)
    reason: str = Field(default="Customer requested cancellation")


class EscalateArgs(BaseModel):
    queue: str = Field(default="logistics-tier2")
    reason: str = Field(..., min_length=4)
    summary: str = Field(..., min_length=4)
    severity: str = Field(default="P2", pattern="^P[1-4]$")
    order_id: str | None = None


class CreateTicketArgs(BaseModel):
    title: str = Field(..., min_length=4, max_length=160)
    description: str = Field(..., min_length=4)
    severity: str = Field(default="P3", pattern="^P[1-4]$")
    category: str = Field(default="support")
    caller_email: str = Field(default="customer@novamart.com")
    kb_refs: list[str] = Field(default_factory=list)


def build_ecommerce_tool_registry(
    retriever: HybridRetriever,
    on_event: Callable[[str, str, str, dict[str, Any]], Any] | None = None,
) -> ToolRegistry:
    registry = ToolRegistry()

    async def handle_search_kb(args: SearchKBArgs, ctx: ToolContext) -> dict[str, Any]:
        hits = retriever.search(args.query, top_k=args.top_k, tenant_id=ctx.user.tenant_id)
        return {"count": len(hits), "hits": [h.to_dict() for h in hits]}

    async def handle_auth_customer(args: AuthCustomerArgs, ctx: ToolContext) -> dict[str, Any]:
        row = ctx.db.fetch_one(
            """
            SELECT customer_id, email, full_name, phone_last4, verification_pin_hash, loyalty_tier
            FROM customers
            WHERE tenant_id = ? AND lower(email) = lower(?)
            """,
            (ctx.user.tenant_id, args.email.strip()),
        )
        if not row:
            return {"authorized": False, "reason": "No customer account matched that email address."}

        code = args.verification_code.strip()
        pin_ok = hmac.compare_digest(hash_password(code), row["verification_pin_hash"])
        phone_ok = hmac.compare_digest(code, row["phone_last4"])
        if not (pin_ok or phone_ok):
            return {"authorized": False, "reason": "Verification PIN / phone last-4 did not match our records."}

        ctx.db.execute(
            "UPDATE voice_sessions SET verified_customer_id = ?, caller_email = ? WHERE session_id = ?",
            (row["customer_id"], row["email"], ctx.session_id),
        )
        return {
            "authorized": True,
            "customer_id": row["customer_id"],
            "full_name": row["full_name"],
            "email": row["email"],
            "loyalty_tier": row["loyalty_tier"],
            "method": "account_pin" if pin_ok else "phone_last4",
        }

    async def handle_get_orders(args: GetOrdersArgs, ctx: ToolContext) -> dict[str, Any]:
        sql = """
            SELECT order_id, product_name, category, quantity, amount_usd, status,
                   carrier, tracking_number, estimated_delivery, shipping_address, ordered_at
            FROM orders
            WHERE tenant_id = ? AND customer_id = ?
        """
        params: list[Any] = [ctx.user.tenant_id, ctx.verified_customer_id]
        if args.category_filter:
            sql += " AND lower(category) = lower(?)"
            params.append(args.category_filter)
        sql += " ORDER BY ordered_at DESC"
        rows = ctx.db.fetch_all(sql, tuple(params))
        for r in rows:
            evts = ctx.db.fetch_all(
                "SELECT checkpoint, location, event_ts FROM order_events WHERE order_id = ? AND tenant_id = ? ORDER BY id ASC",
                (r["order_id"], ctx.user.tenant_id),
            )
            r["timeline"] = evts
        return {"count": len(rows), "orders": rows}

    async def handle_check_address_policy(args: CheckOrderPolicyArgs, ctx: ToolContext) -> dict[str, Any]:
        row = ctx.db.fetch_one(
            "SELECT order_id, product_name, status, amount_usd, carrier, tracking_number, shipping_address, estimated_delivery FROM orders WHERE tenant_id = ? AND customer_id = ? AND order_id = ?",
            (ctx.user.tenant_id, ctx.verified_customer_id, args.order_id.upper()),
        )
        if not row:
            return {"found": False, "order_id": args.order_id, "eligible": False, "reason": "Order not found for authenticated customer."}
        status = row["status"]
        eligible = status in ADDRESS_CHANGE_ALLOWED
        high_value = float(row["amount_usd"]) >= 1000.0
        reason = (
            "Order is still in fulfillment (not yet handed to carrier); free delivery address update is permitted."
            if eligible
            else f"Order is already '{status}' with {row['carrier']}. Direct edits are blocked; escalate for carrier intercept."
        )
        return {
            "found": True,
            "order_id": row["order_id"],
            "status": status,
            "carrier": row["carrier"],
            "current_address": row["shipping_address"],
            "address_change_allowed": eligible,
            "high_value_audit_required": high_value,
            "reason": reason,
        }

    async def handle_update_address(args: UpdateAddressArgs, ctx: ToolContext) -> dict[str, Any]:
        oid = args.order_id.upper()
        row = ctx.db.fetch_one(
            "SELECT order_id, status, shipping_address, carrier FROM orders WHERE tenant_id = ? AND customer_id = ? AND order_id = ?",
            (ctx.user.tenant_id, ctx.verified_customer_id, oid),
        )
        if not row:
            return {"allowed": False, "order_id": oid, "reason": "Order not found for authenticated customer."}
        if row["status"] not in ADDRESS_CHANGE_ALLOWED:
            return {
                "allowed": False,
                "order_id": oid,
                "status": row["status"],
                "carrier": row["carrier"],
                "reason": f"Cannot update address because order is already '{row['status']}'. Escalate to logistics-tier2 for carrier intercept.",
            }
        now = utc_now_iso()
        old_addr = row["shipping_address"]
        ctx.db.execute(
            "UPDATE orders SET shipping_address = ?, updated_at = ? WHERE order_id = ? AND tenant_id = ?",
            (args.new_address.strip(), now, oid, ctx.user.tenant_id),
        )
        ctx.db.execute(
            "INSERT INTO order_events (order_id, tenant_id, checkpoint, location, event_ts) VALUES (?, ?, ?, ?, ?)",
            (oid, ctx.user.tenant_id, f"Delivery address updated via Voxora AI", args.new_address.strip()[:80], now),
        )
        if on_event:
            on_event("order.updated", ctx.user.tenant_id, ctx.trace_id, {"order_id": oid, "action": "address_change"})
        return {
            "allowed": True,
            "order_id": oid,
            "previous_address": old_addr,
            "new_address": args.new_address.strip(),
            "fee_usd": 0.0,
            "updated_at": now,
        }

    async def handle_initiate_return(args: InitiateReturnArgs, ctx: ToolContext) -> dict[str, Any]:
        oid = args.order_id.upper()
        row = ctx.db.fetch_one(
            "SELECT order_id, status, amount_usd, product_name FROM orders WHERE tenant_id = ? AND customer_id = ? AND order_id = ?",
            (ctx.user.tenant_id, ctx.verified_customer_id, oid),
        )
        if not row:
            return {"allowed": False, "order_id": oid, "reason": "Order not found for authenticated customer."}
        if row["status"] not in RETURN_ALLOWED:
            return {"allowed": False, "order_id": oid, "status": row["status"], "reason": "Returns can only be initiated after delivery."}
        now = utc_now_iso()
        rma = f"RMA-{uuid.uuid4().hex[:6].upper()}"
        ctx.db.execute("UPDATE orders SET status = 'return_requested', updated_at = ? WHERE order_id = ? AND tenant_id = ?", (now, oid, ctx.user.tenant_id))
        ctx.db.execute(
            "INSERT INTO order_events (order_id, tenant_id, checkpoint, location, event_ts) VALUES (?, ?, ?, ?, ?)",
            (oid, ctx.user.tenant_id, f"Return requested ({rma}): {args.reason[:60]}", "Returns Portal", now),
        )
        return {
            "allowed": True,
            "order_id": oid,
            "rma_id": rma,
            "refund_amount_usd": row["amount_usd"],
            "refund_eta": "5-7 business days after warehouse inspection",
            "reason": args.reason,
        }

    async def handle_cancel_order(args: CancelOrderArgs, ctx: ToolContext) -> dict[str, Any]:
        oid = args.order_id.upper()
        row = ctx.db.fetch_one(
            "SELECT order_id, status, amount_usd FROM orders WHERE tenant_id = ? AND customer_id = ? AND order_id = ?",
            (ctx.user.tenant_id, ctx.verified_customer_id, oid),
        )
        if not row:
            return {"allowed": False, "order_id": oid, "reason": "Order not found."}
        if row["status"] not in CANCEL_ALLOWED:
            return {"allowed": False, "order_id": oid, "status": row["status"], "reason": f"Order is already '{row['status']}' and cannot be auto-cancelled."}
        now = utc_now_iso()
        ctx.db.execute("UPDATE orders SET status = 'cancelled', updated_at = ? WHERE order_id = ? AND tenant_id = ?", (now, oid, ctx.user.tenant_id))
        ctx.db.execute(
            "INSERT INTO order_events (order_id, tenant_id, checkpoint, location, event_ts) VALUES (?, ?, ?, ?, ?)",
            (oid, ctx.user.tenant_id, f"Order cancelled via Voxora AI", "Order Management", now),
        )
        return {"allowed": True, "order_id": oid, "status": "cancelled", "refund_eta": "24-48 hours"}

    async def handle_create_ticket(args: CreateTicketArgs, ctx: ToolContext) -> dict[str, Any]:
        ticket_id = new_ticket_id()
        now = utc_now_iso()
        queue_map = {
            "shipping": "logistics-tier2",
            "returns": "returns-desk",
            "billing": "billing-care",
            "fraud": "fraud-specialist",
            "security": "fraud-specialist",
        }
        queue = queue_map.get(args.category.lower(), "customer-care")
        ctx.db.execute(
            """
            INSERT INTO tickets (
                ticket_id, tenant_id, session_id, title, description, severity, category,
                status, caller_email, assigned_queue, kb_refs_json, rca_draft,
                handoff_packet_json, idempotency_key, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, '', '{}', NULL, ?, ?)
            """,
            (ticket_id, ctx.user.tenant_id, ctx.session_id, args.title, args.description, args.severity, args.category.lower(), args.caller_email, queue, json_dumps(args.kb_refs), now, now),
        )
        if on_event:
            on_event("ticket.created", ctx.user.tenant_id, ctx.trace_id, {"ticket_id": ticket_id, "severity": args.severity, "category": args.category, "title": args.title})
        return {"ticket_id": ticket_id, "severity": args.severity, "category": args.category.lower(), "assigned_queue": queue, "status": "open"}

    async def handle_escalate(args: EscalateArgs, ctx: ToolContext) -> dict[str, Any]:
        ticket_id = new_ticket_id()
        now = utc_now_iso()
        packet = {
            "escalated_from_session": ctx.session_id,
            "customer_authenticated": bool(ctx.verified_customer_id),
            "customer_id": ctx.verified_customer_id,
            "order_id": args.order_id,
            "queue": args.queue,
            "reason": args.reason,
            "warm_transfer_summary": args.summary,
            "timestamp": now,
        }
        ctx.db.execute(
            """
            INSERT INTO tickets (
                ticket_id, tenant_id, session_id, title, description, severity, category,
                status, caller_email, assigned_queue, kb_refs_json, rca_draft,
                handoff_packet_json, idempotency_key, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'escalation', 'escalated', ?, ?, '[]', '', ?, NULL, ?, ?)
            """,
            (ticket_id, ctx.user.tenant_id, ctx.session_id, f"[HANDOFF] {args.queue}: {args.reason[:78]}", args.summary, args.severity, ctx.user.email, args.queue, json_dumps(packet), now, now),
        )
        if on_event:
            on_event("escalation.requested", ctx.user.tenant_id, ctx.trace_id, {"ticket_id": ticket_id, "queue": args.queue, "severity": args.severity})
        return {"ticket_id": ticket_id, "status": "escalated", "queue": args.queue, "handoff_packet": packet}

    registry.register(ToolSpec("search_knowledge_base", "Search store shipping, return, billing, and auth policies via Hybrid RAG.", SearchKBArgs, RiskTier.LOW, Role.AGENT, handle_search_kb))
    registry.register(ToolSpec("authenticate_customer", "Verify caller identity using registered email + 4-digit PIN or phone last-4.", AuthCustomerArgs, RiskTier.MEDIUM, Role.AGENT, handle_auth_customer))
    registry.register(ToolSpec("get_customer_orders", "Retrieve orders and live carrier tracking checkpoints for authenticated customer.", GetOrdersArgs, RiskTier.LOW, Role.AGENT, handle_get_orders, requires_customer_auth=True))
    registry.register(ToolSpec("check_address_change_eligibility", "Check whether order status allows delivery address modification.", CheckOrderPolicyArgs, RiskTier.LOW, Role.AGENT, handle_check_address_policy, requires_customer_auth=True))
    registry.register(ToolSpec("update_delivery_address", "Update order shipping address when status is processing or packed.", UpdateAddressArgs, RiskTier.HIGH, Role.AGENT, handle_update_address, requires_customer_auth=True))
    registry.register(ToolSpec("initiate_return_refund", "Initiate RMA return & refund on a delivered order.", InitiateReturnArgs, RiskTier.MEDIUM, Role.AGENT, handle_initiate_return, requires_customer_auth=True))
    registry.register(ToolSpec("cancel_order", "Cancel an order still in processing status.", CancelOrderArgs, RiskTier.HIGH, Role.AGENT, handle_cancel_order, requires_customer_auth=True))
    registry.register(ToolSpec("create_support_ticket", "Create a tracked customer support ticket.", CreateTicketArgs, RiskTier.MEDIUM, Role.AGENT, handle_create_ticket))
    registry.register(ToolSpec("escalate_to_human_agent", "Warm-transfer caller to a human specialist queue with summary packet.", EscalateArgs, RiskTier.MEDIUM, Role.AGENT, handle_escalate))
    return registry

"""E-Commerce Orders, Customers & Conversation Analytics Report routes."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query

from voxora.api.deps import AppContainer, get_container, get_current_user
from voxora.domain.models import AuthenticatedUser

router = APIRouter(prefix="/api/v1", tags=["ecommerce"])


@router.get("/orders")
def list_orders(
    status: str | None = Query(default=None),
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    sql = """
        SELECT o.order_id, o.customer_id, c.full_name AS customer_name, c.email AS customer_email,
               c.loyalty_tier, o.product_name, o.category, o.quantity, o.amount_usd,
               o.status, o.carrier, o.tracking_number, o.estimated_delivery,
               o.shipping_address, o.ordered_at, o.updated_at
        FROM orders o
        JOIN customers c ON c.customer_id = o.customer_id
        WHERE o.tenant_id = ?
    """
    params: list[str] = [user.tenant_id]
    if status:
        sql += " AND o.status = ?"
        params.append(status)
    sql += " ORDER BY o.updated_at DESC"
    rows = container.db.fetch_all(sql, tuple(params))
    for r in rows:
        r["address_change_allowed"] = r["status"] in {"processing", "packed"}
        r["timeline"] = container.db.fetch_all(
            "SELECT checkpoint, location, event_ts FROM order_events WHERE order_id = ? AND tenant_id = ? ORDER BY id ASC",
            (r["order_id"], user.tenant_id),
        )
    return {"orders": rows}


@router.get("/customers")
def list_customers(
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    # Intentionally never expose verification_pin_hash
    rows = container.db.fetch_all(
        """
        SELECT customer_id, email, full_name, phone_last4, loyalty_tier, default_address
        FROM customers WHERE tenant_id = ? ORDER BY customer_id
        """,
        (user.tenant_id,),
    )
    return {"customers": rows}


@router.get("/analytics/reports")
def list_analytics_reports(
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    rows = container.db.fetch_all(
        "SELECT * FROM analytics_reports WHERE tenant_id = ? ORDER BY created_at DESC LIMIT 50",
        (user.tenant_id,),
    )
    for r in rows:
        try:
            r["actions_taken"] = json.loads(r.get("actions_taken_json") or "[]")
        except json.JSONDecodeError:
            r["actions_taken"] = []
        r["customer_authenticated"] = bool(r.get("customer_authenticated"))
        r["containment"] = bool(r.get("containment"))

    total = len(rows)
    contained = sum(1 for r in rows if r["containment"])
    avg_csat = round(sum(r["csat_prediction"] for r in rows) / total, 2) if total else 0.0
    avg_qa = round(sum(r["qa_score"] for r in rows) / total, 1) if total else 0.0
    avg_e2e = round(sum(r["avg_e2e_ms"] for r in rows) / total, 1) if total else 0.0

    return {
        "kpis": {
            "total_reports": total,
            "containment_rate_pct": round((contained / total) * 100.0, 1) if total else 0.0,
            "avg_csat_prediction": avg_csat,
            "avg_qa_score": avg_qa,
            "avg_e2e_ms": avg_e2e,
        },
        "reports": rows,
    }


@router.get("/analytics/usage")
def usage_and_cost_report(
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    """Returns token & API cost reports, sentiment breakdown, escalation stats & call history."""
    usage = container.db.fetch_one(
        """
        SELECT COUNT(*) AS turns,
               COALESCE(SUM(prompt_tokens), 0) AS prompt_tokens,
               COALESCE(SUM(completion_tokens), 0) AS completion_tokens,
               COALESCE(SUM(total_tokens), 0) AS total_tokens,
               COALESCE(SUM(estimated_cost_usd), 0.0) AS estimated_cost_usd
        FROM token_usage WHERE tenant_id = ?
        """,
        (user.tenant_id,),
    ) or {"turns": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "estimated_cost_usd": 0.0}

    sentiments = container.db.fetch_all(
        "SELECT COALESCE(sentiment, 'neutral') AS sentiment, COUNT(*) AS cnt FROM analytics_reports WHERE tenant_id = ? GROUP BY sentiment",
        (user.tenant_id,),
    )
    sessions = container.db.fetch_all(
        """
        SELECT session_id, caller_email, status, verified_customer_id, primary_intent,
               qa_score, sentiment, escalation_risk, turn_count, barge_in_count, started_at, ended_at
        FROM voice_sessions WHERE tenant_id = ? ORDER BY started_at DESC LIMIT 25
        """,
        (user.tenant_id,),
    )
    return {
        "usage": {**usage, "estimated_cost_usd": round(float(usage["estimated_cost_usd"]), 6)},
        "sentiment_breakdown": {r["sentiment"]: r["cnt"] for r in sentiments},
        "call_history": sessions,
    }

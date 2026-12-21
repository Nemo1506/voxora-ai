"""Order Service — order tracking, address eligibility policy, updates, cancellations & returns."""

from __future__ import annotations

import uuid
from typing import Any

from voxora.domain.models import utc_now_iso
from voxora.storage.database import Database

ADDRESS_CHANGE_ALLOWED = {"processing", "packed"}
CANCEL_ALLOWED = {"processing"}
RETURN_ALLOWED = {"delivered"}


class OrderService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get_customer_orders(self, tenant_id: str, customer_id: str, category_filter: str | None = None) -> list[dict[str, Any]]:
        sql = """
            SELECT order_id, product_name, category, quantity, amount_usd, status,
                   carrier, tracking_number, estimated_delivery, shipping_address, ordered_at
            FROM orders WHERE tenant_id = ? AND customer_id = ?
        """
        params: list[Any] = [tenant_id, customer_id]
        if category_filter:
            sql += " AND lower(category) = lower(?)"
            params.append(category_filter)
        sql += " ORDER BY ordered_at DESC"
        rows = self.db.fetch_all(sql, tuple(params))
        for r in rows:
            r["timeline"] = self.db.fetch_all(
                "SELECT checkpoint, location, event_ts FROM order_events WHERE order_id = ? AND tenant_id = ? ORDER BY id ASC",
                (r["order_id"], tenant_id),
            )
        return rows

    def check_address_change_eligibility(self, tenant_id: str, customer_id: str, order_id: str) -> dict[str, Any]:
        oid = order_id.upper()
        row = self.db.fetch_one(
            "SELECT order_id, status, amount_usd, carrier, shipping_address FROM orders WHERE tenant_id = ? AND customer_id = ? AND order_id = ?",
            (tenant_id, customer_id, oid),
        )
        if not row:
            return {"found": False, "order_id": oid, "address_change_allowed": False, "reason": "Order not found."}
        eligible = row["status"] in ADDRESS_CHANGE_ALLOWED
        return {
            "found": True,
            "order_id": oid,
            "status": row["status"],
            "carrier": row["carrier"],
            "current_address": row["shipping_address"],
            "address_change_allowed": eligible,
            "high_value_audit_required": float(row["amount_usd"]) >= 1000.0,
            "reason": (
                "Order is still in fulfillment; free delivery address change is allowed."
                if eligible
                else f"Order is already '{row['status']}' with {row['carrier']}. Direct edit blocked; escalate for carrier intercept."
            ),
        }

    def update_delivery_address(self, tenant_id: str, customer_id: str, order_id: str, new_address: str) -> dict[str, Any]:
        oid = order_id.upper()
        row = self.db.fetch_one(
            "SELECT order_id, status, shipping_address, carrier FROM orders WHERE tenant_id = ? AND customer_id = ? AND order_id = ?",
            (tenant_id, customer_id, oid),
        )
        if not row:
            return {"allowed": False, "order_id": oid, "reason": "Order not found."}
        if row["status"] not in ADDRESS_CHANGE_ALLOWED:
            return {"allowed": False, "order_id": oid, "status": row["status"], "carrier": row["carrier"], "reason": f"Order is '{row['status']}'."}
        now = utc_now_iso()
        self.db.execute("UPDATE orders SET shipping_address = ?, updated_at = ? WHERE order_id = ? AND tenant_id = ?", (new_address.strip(), now, oid, tenant_id))
        self.db.execute(
            "INSERT INTO order_events (order_id, tenant_id, checkpoint, location, event_ts) VALUES (?, ?, ?, ?, ?)",
            (oid, tenant_id, "Delivery address updated via Voxora AI", new_address.strip()[:80], now),
        )
        return {"allowed": True, "order_id": oid, "previous_address": row["shipping_address"], "new_address": new_address.strip(), "fee_usd": 0.0, "updated_at": now}

    def initiate_return(self, tenant_id: str, customer_id: str, order_id: str, reason: str) -> dict[str, Any]:
        oid = order_id.upper()
        row = self.db.fetch_one("SELECT order_id, status, amount_usd FROM orders WHERE tenant_id = ? AND customer_id = ? AND order_id = ?", (tenant_id, customer_id, oid))
        if not row:
            return {"allowed": False, "order_id": oid, "reason": "Order not found."}
        if row["status"] not in RETURN_ALLOWED:
            return {"allowed": False, "order_id": oid, "status": row["status"], "reason": "Returns allowed only after delivery."}
        rma = f"RMA-{uuid.uuid4().hex[:6].upper()}"
        now = utc_now_iso()
        self.db.execute("UPDATE orders SET status = 'return_requested', updated_at = ? WHERE order_id = ? AND tenant_id = ?", (now, oid, tenant_id))
        self.db.execute("INSERT INTO order_events (order_id, tenant_id, checkpoint, location, event_ts) VALUES (?, ?, ?, ?, ?)", (oid, tenant_id, f"Return requested ({rma})", "Returns Portal", now))
        return {"allowed": True, "order_id": oid, "rma_id": rma, "refund_amount_usd": row["amount_usd"], "refund_eta": "5-7 business days", "reason": reason}

    def cancel_order(self, tenant_id: str, customer_id: str, order_id: str) -> dict[str, Any]:
        oid = order_id.upper()
        row = self.db.fetch_one("SELECT order_id, status FROM orders WHERE tenant_id = ? AND customer_id = ? AND order_id = ?", (tenant_id, customer_id, oid))
        if not row:
            return {"allowed": False, "order_id": oid, "reason": "Order not found."}
        if row["status"] not in CANCEL_ALLOWED:
            return {"allowed": False, "order_id": oid, "status": row["status"], "reason": f"Order is already '{row['status']}'."}
        now = utc_now_iso()
        self.db.execute("UPDATE orders SET status = 'cancelled', updated_at = ? WHERE order_id = ? AND tenant_id = ?", (now, oid, tenant_id))
        self.db.execute("INSERT INTO order_events (order_id, tenant_id, checkpoint, location, event_ts) VALUES (?, ?, ?, ?, ?)", (oid, tenant_id, "Order cancelled via Voxora AI", "Order Management", now))
        return {"allowed": True, "order_id": oid, "status": "cancelled", "refund_eta": "24-48 hours"}

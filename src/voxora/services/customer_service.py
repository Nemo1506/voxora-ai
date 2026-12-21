"""Customer Service — identity verification, profile & loyalty lookups."""

from __future__ import annotations

import hmac
from typing import Any

from voxora.storage.database import Database
from voxora.storage.seed import hash_password


class CustomerService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def authenticate(self, tenant_id: str, email: str, verification_code: str) -> dict[str, Any]:
        row = self.db.fetch_one(
            """
            SELECT customer_id, email, full_name, phone_last4, verification_pin_hash, loyalty_tier
            FROM customers
            WHERE tenant_id = ? AND lower(email) = lower(?)
            """,
            (tenant_id, email.strip()),
        )
        if not row:
            return {"authorized": False, "reason": "No customer account matched that email address."}
        code = verification_code.strip()
        pin_ok = hmac.compare_digest(hash_password(code), row["verification_pin_hash"])
        phone_ok = hmac.compare_digest(code, row["phone_last4"])
        if not (pin_ok or phone_ok):
            return {"authorized": False, "reason": "Verification PIN / phone last-4 did not match our records."}
        return {
            "authorized": True,
            "customer_id": row["customer_id"],
            "full_name": row["full_name"],
            "email": row["email"],
            "loyalty_tier": row["loyalty_tier"],
            "method": "account_pin" if pin_ok else "phone_last4",
        }

    def list_customers(self, tenant_id: str) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            """
            SELECT customer_id, email, full_name, phone_last4, loyalty_tier, default_address
            FROM customers WHERE tenant_id = ? ORDER BY customer_id
            """,
            (tenant_id,),
        )

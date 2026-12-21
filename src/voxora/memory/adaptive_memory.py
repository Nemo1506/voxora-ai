"""Access-controlled Adaptive Conversational Memory (in-session + cross-session customer recall)."""

from __future__ import annotations

import uuid
from typing import Any

from voxora.domain.models import utc_now_iso
from voxora.storage.database import Database


class AdaptiveMemoryStore:
    """Stores & retrieves sanitized cross-session memories scoped strictly by (tenant_id, customer_id)."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def record(
        self,
        *,
        tenant_id: str,
        customer_id: str,
        source_session_id: str,
        summary: str,
        memory_type: str = "interaction_summary",
    ) -> str:
        if not customer_id:
            raise ValueError("Refusing to persist customer memory without verified customer_id.")
        mid = f"mem-{uuid.uuid4().hex[:10]}"
        self.db.execute(
            """
            INSERT INTO customer_memory (memory_id, tenant_id, customer_id, source_session_id, memory_type, summary, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (mid, tenant_id, customer_id, source_session_id, memory_type, summary[:320], utc_now_iso()),
        )
        return mid

    def recall(
        self,
        *,
        tenant_id: str,
        verified_customer_id: str | None,
        limit: int = 3,
    ) -> list[dict[str, Any]]:
        """Access control: unauthenticated callers ALWAYS receive an empty list."""
        if not verified_customer_id:
            return []
        return self.db.fetch_all(
            """
            SELECT memory_id, source_session_id, memory_type, summary, created_at
            FROM customer_memory
            WHERE tenant_id = ? AND customer_id = ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (tenant_id, verified_customer_id, limit),
        )

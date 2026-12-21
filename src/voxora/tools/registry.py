"""Risk-tiered Pydantic tool registry with RBAC, customer-auth gates, idempotency, and audit logging."""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ValidationError as PydanticValidationError

from voxora.domain.models import AuthenticatedUser, RiskTier, Role, utc_now_iso
from voxora.observability.metrics import metrics
from voxora.security.audit import AuditLogger
from voxora.storage.database import Database, json_dumps


@dataclass(slots=True)
class ToolContext:
    user: AuthenticatedUser
    session_id: str
    trace_id: str
    db: Database
    audit: AuditLogger
    approval_token: str | None = None
    verified_customer_id: str | None = None


@dataclass(slots=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    risk_tier: RiskTier
    min_role: Role
    handler: Callable[[BaseModel, ToolContext], Awaitable[dict[str, Any]]]
    requires_customer_auth: bool = False

    def to_json_schema(self) -> dict[str, Any]:
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        return {
            "type": "function",
            "name": self.name,
            "description": f"[{self.risk_tier.value.upper()} RISK{' | AUTH REQUIRED' if self.requires_customer_auth else ''}] {self.description}",
            "parameters": schema,
        }


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def list_schemas(self) -> list[dict[str, Any]]:
        return [t.to_json_schema() for t in self._tools.values()]

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    async def execute(
        self,
        name: str,
        raw_args: dict[str, Any],
        ctx: ToolContext,
        *,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        spec = self._tools.get(name)
        if spec is None:
            metrics.inc("voxora_tool_calls_total", labels={"tool": name, "outcome": "unknown"})
            return {"ok": False, "error": f"Unknown tool: {name}", "risk_tier": "low", "audit_hash": None}

        # Staff RBAC check
        if not ctx.user.has_role(spec.min_role):
            audit_res = ctx.audit.append(
                tenant_id=ctx.user.tenant_id,
                actor=ctx.user.email,
                action=f"tool.{name}",
                resource=ctx.session_id,
                risk_tier=spec.risk_tier.value,
                outcome="denied_rbac",
                details={"required_role": spec.min_role.value, "actual_role": ctx.user.role.value},
            )
            metrics.inc("voxora_tool_calls_total", labels={"tool": name, "outcome": "denied_rbac"})
            return {
                "ok": False,
                "error": f"Insufficient role ({ctx.user.role.value}); requires {spec.min_role.value}.",
                "risk_tier": spec.risk_tier.value,
                "audit_hash": audit_res["entry_hash"],
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            }

        # Customer in-call identity verification gate
        if spec.requires_customer_auth and not ctx.verified_customer_id:
            audit_res = ctx.audit.append(
                tenant_id=ctx.user.tenant_id,
                actor=ctx.user.email,
                action=f"tool.{name}",
                resource=ctx.session_id,
                risk_tier=spec.risk_tier.value,
                outcome="denied_unauthenticated_customer",
                details={"trace_id": ctx.trace_id},
            )
            metrics.inc("voxora_tool_calls_total", labels={"tool": name, "outcome": "auth_required"})
            return {
                "ok": False,
                "name": name,
                "requires_customer_auth": True,
                "error": "Customer must be authenticated (email + 4-digit PIN or phone last 4) before accessing or modifying order data.",
                "risk_tier": spec.risk_tier.value,
                "audit_hash": audit_res["entry_hash"],
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            }

        # Schema validation
        try:
            validated = spec.args_model.model_validate(raw_args)
        except PydanticValidationError as exc:
            return {
                "ok": False,
                "name": name,
                "error": f"Invalid arguments: {exc.errors()}",
                "risk_tier": spec.risk_tier.value,
                "audit_hash": None,
                "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            }

        # Idempotency check
        if idempotency_key:
            cached = ctx.db.fetch_one(
                "SELECT result_json FROM tool_idempotency WHERE tenant_id = ? AND idempotency_key = ?",
                (ctx.user.tenant_id, idempotency_key),
            )
            if cached:
                payload = json.loads(cached["result_json"])
                payload["idempotent_replay"] = True
                return payload

        try:
            data = await spec.handler(validated, ctx)
            ok = bool(data.get("authorized", True)) if name == "authenticate_customer" else bool(data.get("allowed", True)) if name == "update_delivery_address" else True
            outcome = "allowed" if ok else "policy_blocked"
        except Exception as exc:
            data = {"error": f"{type(exc).__name__}: {exc}"}
            outcome = "error"
            ok = False

        latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        audit_res = ctx.audit.append(
            tenant_id=ctx.user.tenant_id,
            actor=ctx.verified_customer_id or ctx.user.email,
            action=f"tool.{name}",
            resource=str(data.get("order_id") or data.get("ticket_id") or data.get("customer_id") or ctx.session_id),
            risk_tier=spec.risk_tier.value,
            outcome=outcome,
            details={"trace_id": ctx.trace_id, "latency_ms": latency_ms, "idempotency_key": idempotency_key},
        )
        metrics.inc("voxora_tool_calls_total", labels={"tool": name, "outcome": outcome})
        result = {
            "ok": ok,
            "name": name,
            "risk_tier": spec.risk_tier.value,
            "data": data,
            "audit_hash": audit_res["entry_hash"],
            "latency_ms": latency_ms,
        }
        if ok and idempotency_key:
            ctx.db.execute(
                """
                INSERT OR IGNORE INTO tool_idempotency (tenant_id, idempotency_key, tool_name, result_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (ctx.user.tenant_id, idempotency_key, name, json_dumps(result), utc_now_iso()),
            )
        return result


def new_ticket_id() -> str:
    return f"SUP-{uuid.uuid4().hex[:6].upper()}"

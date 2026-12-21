"""Shared state schema flowing through the 6-agent Voxora AI LangGraph DAG."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class NodeTrace:
    node: str
    status: str
    duration_ms: float
    summary: str
    retries: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "node": self.node,
            "status": self.status,
            "duration_ms": round(self.duration_ms, 2),
            "summary": self.summary,
            "retries": self.retries,
        }


@dataclass(slots=True)
class OrchestratorState:
    session_id: str
    tenant_id: str
    trace_id: str
    raw_user_text: str
    history: list[dict[str, str]] = field(default_factory=list)
    session_context: dict[str, Any] = field(default_factory=dict)

    # 1. IntentAgent
    intent: str = "general_support"
    intent_confidence: float = 0.0
    extracted_entities: dict[str, str] = field(default_factory=dict)

    # 2. SecurityPolicyAgent
    customer_verified: bool = False
    verified_customer_id: str | None = None
    active_order: dict[str, Any] | None = None
    context_summary: str = ""
    sanitized_text: str = ""
    pii_redactions: int = 0
    pii_categories: list[str] = field(default_factory=list)
    guardrail_blocked: bool = False
    guardrail_flags: list[str] = field(default_factory=list)
    guardrail_risk: float = 0.0
    security_message: str = ""

    # 3. KnowledgeAgent (RAG / Qdrant)
    rag_hits: list[dict[str, Any]] = field(default_factory=list)
    rag_backend: str = "embedded-hybrid-rrf"
    rag_ms: float = 0.0

    # 4. OrderManagementAgent
    order_route: str = "none"
    requires_auth_prompt: bool = False

    # 5. CustomerSupportAgent
    handoff_required: bool = False
    handoff_queue: str = ""

    # 6. ResponseAgent
    response_mode: str = "voice_standard"
    route_path: list[str] = field(default_factory=list)

    # Execution trace
    node_traces: list[NodeTrace] = field(default_factory=list)

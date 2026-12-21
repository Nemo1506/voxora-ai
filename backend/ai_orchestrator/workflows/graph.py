"""LangGraph-compatible 6-agent StateGraph DAG with routing, retries, state & human handoff."""

from __future__ import annotations

import asyncio
import time
from typing import Awaitable, Callable

from voxora.infra.qdrant_store import VectorStore
from voxora.orchestrator.agents import (
    CustomerSupportAgent,
    IntentAgent,
    OrderManagementAgent,
    ResponseAgent,
    SecurityPolicyAgent,
)
from voxora.orchestrator.state import NodeTrace, OrchestratorState

NodeFn = Callable[[OrchestratorState], Awaitable[tuple[OrchestratorState, str]]]


class VoxoraStateGraph:
    """Executes LangGraph-style nodes with bounded retries and conditional routing."""

    def __init__(self, *, max_retries: int = 2) -> None:
        self._nodes: dict[str, NodeFn] = {}
        self.max_retries = max_retries

    def add_node(self, name: str, fn: NodeFn) -> None:
        self._nodes[name] = fn

    async def run_node_with_retry(self, name: str, state: OrchestratorState) -> NodeTrace:
        fn = self._nodes[name]
        t0 = time.perf_counter()
        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                _, summary = await fn(state)
                state.route_path.append(name)
                status = "blocked" if (name == "security_policy_agent" and state.guardrail_blocked) else "ok"
                return NodeTrace(node=name, status=status, duration_ms=(time.perf_counter() - t0) * 1000.0, summary=summary, retries=attempt)
            except Exception as exc:
                last_err = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(0.01 * (attempt + 1))
        return NodeTrace(node=name, status="error", duration_ms=(time.perf_counter() - t0) * 1000.0, summary=f"Failed: {last_err}", retries=self.max_retries)


class VoxoraOrchestrator:
    """6-Agent DAG: Intent || Security/Policy -> (Knowledge || Order || Support) -> Response."""

    AGENT_NAMES = [
        "intent_agent",
        "security_policy_agent",
        "knowledge_agent",
        "order_management_agent",
        "customer_support_agent",
        "response_agent",
    ]

    def __init__(self, vector_store: VectorStore, *, redact_pii_enabled: bool = True) -> None:
        self.vector_store = vector_store
        self.intent_agent = IntentAgent()
        self.security_agent = SecurityPolicyAgent(redact_enabled=redact_pii_enabled)
        self.order_agent = OrderManagementAgent()
        self.support_agent = CustomerSupportAgent()
        self.response_agent = ResponseAgent()
        self.graph = VoxoraStateGraph(max_retries=2)
        self.graph.add_node("intent_agent", self.intent_agent.run)
        self.graph.add_node("security_policy_agent", self.security_agent.run)
        self.graph.add_node("knowledge_agent", self._knowledge_node)
        self.graph.add_node("order_management_agent", self.order_agent.run)
        self.graph.add_node("customer_support_agent", self.support_agent.run)
        self.graph.add_node("response_agent", self.response_agent.run)

    def set_redact_pii(self, enabled: bool) -> None:
        self.security_agent.redact_enabled = enabled

    async def _knowledge_node(self, state: OrchestratorState) -> tuple[OrchestratorState, str]:
        t0 = time.perf_counter()
        hits = await self.vector_store.search(state.raw_user_text, top_k=4, tenant_id=state.tenant_id)
        state.rag_hits = [h.to_dict() for h in hits]
        state.rag_backend = self.vector_store.backend_name
        state.rag_ms = (time.perf_counter() - t0) * 1000.0
        return state, f"backend={state.rag_backend} · hits={len(state.rag_hits)} · {state.rag_ms:.2f}ms"

    async def run_turn_analysis(self, state: OrchestratorState) -> OrchestratorState:
        # Stage A (Parallel): Intent Agent + Security/Policy Agent
        stage_a = await asyncio.gather(
            self.graph.run_node_with_retry("intent_agent", state),
            self.graph.run_node_with_retry("security_policy_agent", state),
        )
        state.node_traces.extend(stage_a)

        # Conditional routing: skip domain/RAG agents if Security/Policy blocked input
        if not state.guardrail_blocked:
            # Stage B (Parallel): Knowledge + Order Management + Customer Support Agents
            stage_b = await asyncio.gather(
                self.graph.run_node_with_retry("knowledge_agent", state),
                self.graph.run_node_with_retry("order_management_agent", state),
                self.graph.run_node_with_retry("customer_support_agent", state),
            )
            state.node_traces.extend(stage_b)

        # Stage C: Response Agent synthesizes final routing strategy
        resp_trace = await self.graph.run_node_with_retry("response_agent", state)
        state.node_traces.append(resp_trace)
        return state

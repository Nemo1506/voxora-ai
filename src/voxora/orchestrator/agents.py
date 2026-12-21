"""Six specialized Voxora AI LangGraph agents: Intent, Security/Policy, Knowledge, Order, Support & Response."""

from __future__ import annotations

import re

from voxora.orchestrator.state import OrchestratorState
from voxora.security.guardrails import evaluate_input
from voxora.security.pii import redact_pii
from voxora.voice.providers.llm_local_agent import classify_intent

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PIN_RE = re.compile(r"(?:pin|code|otp|last\s*4|digits?|is|:)?\s*\b(\d{4})\b", re.I)
_ORDER_ID_RE = re.compile(r"\b(ORD-\d{4,6})\b", re.I)
_ADDR_RE = re.compile(
    r"(?:address\s+to|deliver\s+to|ship\s+to|update\s+to|change\s+(?:it\s+)?to|new\s+address(?:\s+is|:)?)\s+(.{8,160})",
    re.I,
)


class IntentAgent:
    """1. Classifies caller intent and extracts operational slots."""

    name = "intent_agent"

    async def run(self, state: OrchestratorState) -> tuple[OrchestratorState, str]:
        text = state.raw_user_text
        intent = classify_intent(text)
        entities: dict[str, str] = {}
        if m := _EMAIL_RE.search(text):
            entities["email"] = m.group(0)
        if _PIN_RE.search(text):
            entities["pin_present"] = "true"
        if m := _ORDER_ID_RE.search(text):
            entities["order_id"] = m.group(1).upper()
        if m := _ADDR_RE.search(text):
            entities["new_address"] = m.group(1).strip(" .")

        confidence = 0.94 if intent != "general_support" else 0.72
        if entities:
            confidence = min(0.99, confidence + 0.04)

        state.intent = intent
        state.intent_confidence = round(confidence, 2)
        state.extracted_entities = entities
        return state, f"intent={intent} ({confidence:.0%}) · entities={list(entities.keys()) or ['none']}"


class SecurityPolicyAgent:
    """2. Hydrates session auth state, redacts PII/PIN & screens prompt injection."""

    name = "security_policy_agent"

    def __init__(self, *, redact_enabled: bool = True) -> None:
        self.redact_enabled = redact_enabled

    async def run(self, state: OrchestratorState) -> tuple[OrchestratorState, str]:
        ctx = state.session_context or {}
        state.verified_customer_id = ctx.get("verified_customer_id")
        state.customer_verified = bool(state.verified_customer_id)
        state.active_order = ctx.get("last_order")

        raw = state.raw_user_text
        if self.redact_enabled:
            pii_res = redact_pii(raw, include_emails=False)
            state.sanitized_text = re.sub(r"(?i)(pin|code|otp)\s*(is|=|:)?\s*\d{4}", r"\1 [REDACTED_PIN]", pii_res.redacted_text)
            state.pii_redactions = pii_res.count
            state.pii_categories = pii_res.categories
        else:
            state.sanitized_text = raw
            state.pii_redactions = 0
            state.pii_categories = []

        verdict = evaluate_input(raw)
        state.guardrail_blocked = verdict.blocked
        state.guardrail_flags = verdict.flags
        state.guardrail_risk = verdict.risk_score
        state.security_message = verdict.message

        state.context_summary = (
            f"auth={'verified' if state.customer_verified else 'unverified'} | "
            f"risk={verdict.risk_score} | pii_redacted={state.pii_redactions}"
        )
        return state, ("BLOCKED · " if verdict.blocked else "CLEAR · ") + state.context_summary


class OrderManagementAgent:
    """4. Evaluates order-domain routing, auth gates & address/return/cancel eligibility."""

    name = "order_management_agent"

    async def run(self, state: OrchestratorState) -> tuple[OrchestratorState, str]:
        order_intents = {
            "order_tracking_and_address_change",
            "order_tracking",
            "address_change",
            "return_or_refund",
            "order_cancellation",
        }
        if state.intent == "customer_authentication":
            state.order_route = "authenticate_and_fetch_orders"
            state.requires_auth_prompt = False
        elif state.intent in order_intents and not state.customer_verified:
            state.order_route = "auth_gate_required"
            state.requires_auth_prompt = True
        elif state.intent in order_intents and state.customer_verified:
            st = (state.active_order or {}).get("status", "unknown")
            state.order_route = f"authorized_order_op (status={st})"
            state.requires_auth_prompt = False
        else:
            state.order_route = "skipped"
            state.requires_auth_prompt = False
        return state, f"route={state.order_route}"


class CustomerSupportAgent:
    """5. Determines whether human warm-transfer escalation is required & selects queue."""

    name = "customer_support_agent"

    async def run(self, state: OrchestratorState) -> tuple[OrchestratorState, str]:
        low = state.raw_user_text.lower()
        active_status = (state.active_order or {}).get("status", "")
        if state.intent == "human_escalation" or any(k in low for k in ("speak to", "human agent", "manager")):
            state.handoff_required = True
            state.handoff_queue = "customer-care-tier2"
        elif state.intent in {"address_change", "order_tracking_and_address_change"} and state.customer_verified and active_status in {"shipped", "out_for_delivery"}:
            state.handoff_required = True
            state.handoff_queue = "logistics-tier2"
        elif state.intent == "billing_inquiry" and "twice" in low:
            state.handoff_required = True
            state.handoff_queue = "billing-care"
        else:
            state.handoff_required = False
            state.handoff_queue = ""
        return state, f"handoff={'YES -> ' + state.handoff_queue if state.handoff_required else 'no (autonomous)'}"


class ResponseAgent:
    """6. Chooses final voice response synthesis strategy from combined multi-agent state."""

    name = "response_agent"

    async def run(self, state: OrchestratorState) -> tuple[OrchestratorState, str]:
        if state.guardrail_blocked:
            state.response_mode = "security_refusal"
        elif state.requires_auth_prompt:
            state.response_mode = "request_verification"
        elif state.handoff_required:
            state.response_mode = f"warm_transfer:{state.handoff_queue}"
        elif state.rag_hits:
            state.response_mode = "rag_grounded_voice"
        else:
            state.response_mode = "voice_standard"
        return state, f"mode={state.response_mode} · citations={len(state.rag_hits)}"

"""Voxora AI E-Commerce Autonomous Voice Agent (intent detection, auth gate, multi-turn order ops)."""

from __future__ import annotations

import asyncio
import re
from typing import Any, AsyncIterator

from voxora.voice.contracts import LLMStreamEvent

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PIN_RE = re.compile(r"(?:pin|code|otp|last\s*4|digits?|is|:)?\s*\b(\d{4})\b", re.I)
_ADDR_RE = re.compile(
    r"(?:address\s+to|deliver\s+to|ship\s+to|update\s+to|change\s+(?:it\s+)?to|new\s+address(?:\s+is|:)?)\s+(.{8,160})",
    re.I,
)
_ORDER_ID_RE = re.compile(r"\b(ORD-\d{4,6})\b", re.I)


def classify_intent(text: str) -> str:
    low = text.lower()
    if _EMAIL_RE.search(text) and _PIN_RE.search(text):
        return "customer_authentication"
    if any(k in low for k in ("where is my order", "track", "ordered", "status")) and any(k in low for k in ("address", "change", "deliver", "ship")):
        return "order_tracking_and_address_change"
    if any(k in low for k in ("address", "reroute", "change delivery", "update shipping")):
        return "address_change"
    if any(k in low for k in ("return", "refund", "damaged", "broken", "defective", "replace")):
        return "return_or_refund"
    if any(k in low for k in ("cancel", "stop my order")):
        return "order_cancellation"
    if any(k in low for k in ("double charge", "charged twice", "invoice", "receipt", "billing")):
        return "billing_inquiry"
    if any(k in low for k in ("human", "agent", "representative", "manager", "escalate", "speak to someone")):
        return "human_escalation"
    if any(k in low for k in ("where is", "order", "track", "shipping", "delivery", "package", "laptop")):
        return "order_tracking"
    return "general_support"


class VoxoraEcommerceAgent:
    """Deterministic zero-key E-Commerce voice agent enforcing the 9-step Voxora AI workflow."""

    name = "voxora-ecommerce-agent"

    async def stream_turn(
        self,
        *,
        user_text: str,
        history: list[dict[str, str]],
        rag_hits: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        tenant_id: str,
        user_email: str,
        session_state: dict[str, Any] | None = None,
    ) -> AsyncIterator[LLMStreamEvent]:
        state = session_state or {}
        verified_cid = state.get("verified_customer_id")
        last_order = state.get("last_order")
        pending_intent = state.get("pending_intent")
        low = user_text.lower()
        intent = classify_intent(user_text)

        email_match = _EMAIL_RE.search(user_text)
        pin_match = _PIN_RE.search(user_text)
        addr_match = _ADDR_RE.search(user_text)
        oid_match = _ORDER_ID_RE.search(user_text)

        tool_calls: list[tuple[str, dict[str, Any]]] = []
        reply = ""

        # Step 4: Caller provides email + 4-digit PIN / phone last 4
        if email_match and pin_match:
            email = email_match.group(0)
            pin = pin_match.group(1)
            tool_calls.append(("authenticate_customer", {"email": email, "verification_code": pin}))
            # Pipeline refreshes verified_customer_id on auth success and injects order fetch next
            tool_calls.append(("get_customer_orders", {}))
            reply = (
                "Thank you for verifying your identity. I am retrieving your order details and checking "
                "delivery change eligibility right now."
            )

        # Authenticated flow: Customer gives a new delivery address
        elif verified_cid and addr_match and last_order:
            new_addr = addr_match.group(1).strip(" .")
            oid = oid_match.group(1).upper() if oid_match else last_order["order_id"]
            if last_order.get("status") in {"processing", "packed"}:
                tool_calls.append(("update_delivery_address", {"order_id": oid, "new_address": new_addr}))
                reply = (
                    f"Done! Your delivery address for order {oid} has been updated to {new_addr} with zero fee. "
                    "You will receive a confirmation notification shortly. Is there anything else I can help you with?"
                )
            else:
                tool_calls.append(("check_address_change_eligibility", {"order_id": oid}))
                tool_calls.append(
                    (
                        "escalate_to_human_agent",
                        {
                            "queue": "logistics-tier2",
                            "reason": f"Address change requested after dispatch ({last_order.get('status')})",
                            "summary": f"Authenticated customer requested reroute of {oid} to {new_addr}. Blocked by shipping policy.",
                            "severity": "P2",
                            "order_id": oid,
                        },
                    )
                )
                reply = (
                    f"Order {oid} has already shipped via {last_order.get('carrier', 'our carrier')}, so policy does not allow "
                    "a direct address update. I have escalated a carrier intercept request to our Logistics Tier-2 team "
                    "with your warm-transfer summary."
                )

        # Authenticated flow: Order tracking / address change inquiry
        elif verified_cid and intent in {"order_tracking_and_address_change", "order_tracking", "address_change"}:
            tool_calls.append(("get_customer_orders", {}))
            if last_order:
                tool_calls.append(("check_address_change_eligibility", {"order_id": last_order["order_id"]}))
                st = last_order["status"]
                if st in {"processing", "packed"}:
                    reply = (
                        f"Your order {last_order['order_id']} ({last_order['product_name']}) is currently {st} "
                        f"and scheduled for delivery around {last_order['estimated_delivery']}. "
                        "Because it has not shipped yet, a delivery address change is allowed for free. "
                        "Just tell me the new street address and I will update it right away."
                    )
                else:
                    tool_calls.append(
                        (
                            "escalate_to_human_agent",
                            {
                                "queue": "logistics-tier2",
                                "reason": f"Carrier intercept needed for {last_order['order_id']} ({st})",
                                "summary": f"Order {last_order['order_id']} is already {st} with {last_order['carrier']}. Customer asked to change address.",
                                "severity": "P2",
                                "order_id": last_order["order_id"],
                            },
                        )
                    )
                    reply = (
                        f"Your order {last_order['order_id']} ({last_order['product_name']}) is already {st} with {last_order['carrier']}. "
                        "Direct address changes are blocked once in transit, so I escalated a carrier intercept ticket to Logistics Tier-2."
                    )
            else:
                reply = "I am checking your order history and shipping status now."

        # Authenticated flow: Return / Refund
        elif verified_cid and intent == "return_or_refund":
            oid = oid_match.group(1).upper() if oid_match else (last_order["order_id"] if last_order else "")
            if oid:
                tool_calls.append(("initiate_return_refund", {"order_id": oid, "reason": user_text[:140]}))
                reply = (
                    f"I processed your return and refund eligibility check for order {oid}. "
                    "Once approved, refunds return to your original payment method within five to seven business days."
                )
            else:
                tool_calls.append(("get_customer_orders", {}))
                reply = "Let me pull up your delivered orders first so we can select the right item to return."

        # Authenticated flow: Cancel order
        elif verified_cid and intent == "order_cancellation":
            oid = oid_match.group(1).upper() if oid_match else (last_order["order_id"] if last_order else "")
            if oid:
                tool_calls.append(("cancel_order", {"order_id": oid, "reason": user_text[:140]}))
                reply = (
                    f"I checked the cancellation cutoff policy for order {oid}. "
                    "If the order is still processing, it has been cancelled and your refund will release within 24 to 48 hours."
                )
            else:
                tool_calls.append(("get_customer_orders", {}))
                reply = "Let me check which order you would like to cancel."

        # Unauthenticated gate for any account/order intent (Step 4!)
        elif not verified_cid and intent in {
            "order_tracking_and_address_change",
            "order_tracking",
            "address_change",
            "return_or_refund",
            "order_cancellation",
            "billing_inquiry",
        }:
            # Save pending intent for follow-up after authentication
            state["pending_intent"] = intent
            reply = (
                "I would be happy to check your order status and help with that request. "
                "For your account security, please verify your identity first by sharing your registered "
                "email address and your 4-digit account PIN—or the last four digits of your phone number."
            )

        elif intent == "human_escalation" or "speak to" in low:
            tool_calls.append(
                (
                    "escalate_to_human_agent",
                    {
                        "queue": "customer-care-tier2",
                        "reason": "Customer requested live human representative",
                        "summary": f"Transferred after {len(history)} turn(s). Last message: {user_text[:180]}",
                        "severity": "P2",
                        "order_id": last_order["order_id"] if last_order else None,
                    },
                )
            )
            reply = (
                "Of course. I am transferring you to a live support specialist with a full summary of your conversation "
                "so you will not have to repeat yourself."
            )

        elif intent == "billing_inquiry":
            tool_calls.append(
                (
                    "create_support_ticket",
                    {
                        "title": "Customer billing / invoice inquiry",
                        "description": user_text[:240],
                        "severity": "P2" if "charge" in low else "P4",
                        "category": "billing",
                        "caller_email": user_email,
                        "kb_refs": [h["doc_id"] for h in rag_hits[:2]],
                    },
                )
            )
            reply = (
                "I have opened a ticket with our billing team to investigate your request. "
                "Pending authorization holds normally release within three to five business days."
            )

        elif rag_hits:
            top = rag_hits[0]
            reply = (
                f"According to our {top['title']}, {top['snippet'][:220]} "
                "To access your account or update an order, please share your registered email and 4-digit PIN."
            )
        else:
            reply = (
                "Welcome to Voxora AI Customer Support. I can track your orders, check and update delivery addresses, "
                "process eligible returns or cancellations, or connect you with a live specialist. How can I help today?"
            )

        for t_name, t_args in tool_calls:
            yield LLMStreamEvent(kind="tool_call", tool_name=t_name, tool_args=t_args, provider=self.name)

        # Keep streaming natural and fast
        words = reply.split(" ")
        for i in range(0, len(words), 5):
            piece = " ".join(words[i : i + 5])
            if i + 5 < len(words):
                piece += " "
            yield LLMStreamEvent(kind="text", text=piece, provider=self.name)
            await asyncio.sleep(0.01)

        yield LLMStreamEvent(kind="done", provider=self.name)


# Backward alias for existing imports
DeterministicHelpdeskAgent = VoxoraEcommerceAgent

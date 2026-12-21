---
id: human-escalation-sla
title: Human Agent Escalation & Warm-Transfer SLA
category: operations
tags: [escalate, human, agent, representative, manager, handoff, complaint, sla]
---

# Human Agent Escalation & Warm-Transfer SLA

## When to Escalate Immediately
- Address change requested on an already **`shipped`** or **`out_for_delivery`** order (queue: `logistics-tier2`).
- Disputed charges, fraud claims, or repeated authentication failure (queue: `fraud-specialist`).
- Caller explicitly asks for a human representative or exhibits high frustration (queue: `customer-care-tier2`).

## Warm-Transfer Packet
Every escalation attaches: caller identity status, primary intent, order ID & status, actions attempted, KB policy citations, sentiment score, and conversation summary so the customer never has to repeat themselves.

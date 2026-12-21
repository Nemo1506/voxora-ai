---
id: order-cancellation-policy
title: Order Cancellation & Refund Cutoff Policy
category: orders
tags: [cancel, cancellation, stop, refund, void, order]
---

# Order Cancellation & Refund Cutoff Policy

## Cancellation Rules
- **`processing`:** Instant cancellation allowed with full refund release in 24–48 hours.
- **`packed`:** Attempt warehouse hold via `create_support_ticket` to `fulfillment-ops`.
- **`shipped` / `out_for_delivery`:** Cannot cancel in transit; instruct customer to refuse delivery or initiate a return after arrival.

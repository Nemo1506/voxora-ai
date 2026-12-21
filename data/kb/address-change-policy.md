---
id: address-change-policy
title: Delivery Address Change & Carrier Reroute Policy
category: shipping
tags: [address, change, delivery, shipping, reroute, modify, intercept, laptop]
---

# Delivery Address Change & Carrier Reroute Policy

## Eligibility Rules
- **`processing` or `packed`:** Self-service delivery address change is **ALLOWED** with zero fee. Execute `update_delivery_address` immediately after customer authentication and confirm the new street address back to the caller.
- **`shipped` or `out_for_delivery`:** Direct address modification is **NOT ALLOWED** because the parcel is already in carrier custody. Do NOT alter the database record. Instead, call `escalate_to_human_agent(queue="logistics-tier2")` to request a carrier intercept / reroute.
- **`delivered`:** Address change is **DENIED**; offer return or missing-package investigation if the customer did not receive the order.

## Fraud & High-Value Electronics Rule
For orders exceeding `$1,000` (such as laptops), verify customer identity before any update and log the change to the SHA-256 hash-chained audit ledger with `risk_tier="high"`.

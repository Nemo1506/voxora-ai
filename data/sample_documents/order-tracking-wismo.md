---
id: order-tracking-wismo
title: Order Tracking & Where Is My Order (WISMO) Policy
category: shipping
tags: [wismo, where, order, tracking, status, delivery, laptop, package, carrier]
---

# Order Tracking & Where Is My Order (WISMO) Policy

## Mandatory Authentication Gate
Before disclosing any order ID, product name, tracking number, carrier, or shipping address, Voxora AI **must authenticate the customer** using `authenticate_customer(email, verification_code)` (4-digit account PIN or last 4 digits of registered phone).

## Fulfillment Workflow
1. After successful verification, call `get_customer_orders` or `get_order_details` to retrieve live order status and checkpoint timeline.
2. Read out the concise summary: product name, current status (`processing`, `packed`, `shipped`, `out_for_delivery`, `delivered`), carrier, and estimated delivery date.
3. If the customer also asks to change the delivery address, immediately run `check_address_change_eligibility` before attempting any update.

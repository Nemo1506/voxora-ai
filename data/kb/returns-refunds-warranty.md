---
id: returns-refunds-warranty
title: Returns, Refunds & Damaged Item Warranty Policy
category: returns
tags: [return, refund, damaged, broken, defective, monitor, warranty, replacement]
---

# Returns, Refunds & Damaged Item Warranty Policy

## Return Window
- Standard electronics & accessories: **30 days** from `delivered` date in original condition.
- Damaged or defective on arrival (DOA): Priority replacement or full refund initiated immediately upon verification.

## Process
1. Authenticate the customer before pulling order history.
2. Confirm the order status is `delivered` and calculate days since delivery.
3. For eligible requests, execute `initiate_return_refund` to mark the order `return_requested` and issue a prepaid return label reference.
4. Refunds return to the original payment method within **5–7 business days** after warehouse inspection.

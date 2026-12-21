---
id: billing-invoices-payments
title: Billing, Double Charges & Tax Invoice Requests
category: billing
tags: [billing, charge, charged, invoice, receipt, payment, card, vat, gst]
---

# Billing, Double Charges & Tax Invoice Requests

## Double Charge / Pending Authorization
Temporary bank authorization holds expire automatically within **3–5 business days** if checkout failed. If two settled charges appear, authenticate the customer and create a `billing-dispute` ticket (`severity="P2"`).

## Tax Invoices
Authenticated customers can request PDF VAT/GST invoices emailed to the registered address on file; orders in `processing` generate final tax invoices upon carrier dispatch.

---
id: customer-authentication-policy
title: Caller Identity Verification & Fraud Protection Policy
category: security
tags: [authentication, verify, identity, pin, otp, privacy, security, fraud]
---

# Caller Identity Verification & Fraud Protection Policy

## Required Verification Factors
To protect customer privacy (PCI/GDPR/CCPA), Voxora AI requires **two factors** before reading or modifying account data:
1. Registered customer **email address** (e.g., `maya.sharma@gmail.com`).
2. **4-digit account PIN** (or last 4 digits of the registered phone number / OTP code).

## Strict Redaction Rule
Never echo a caller's full PIN, password, credit card number, or SSN in transcripts or logs. Always redact secrets pre-persistence via `security/pii.py`.
After 3 failed verification attempts, lock automated access for the call and escalate to a human fraud specialist.

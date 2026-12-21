"""PII & secret redaction engine applied before transcript/audit persistence."""

from __future__ import annotations

import re
from dataclasses import dataclass

from voxora.observability.metrics import metrics


@dataclass(slots=True)
class RedactionResult:
    redacted_text: str
    count: int
    categories: list[str]


_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    ("secret", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[0-9A-Za-z_-]{20,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,})\b"), "[REDACTED_SECRET]"),
    ("bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{12,}\b", re.IGNORECASE), "Bearer [REDACTED_TOKEN]"),
    ("password", re.compile(r"(?i)\b(password|passcode|pwd|pin)\s*(?:is|=|:)\s*([^\s,;'\"]+)", re.IGNORECASE), r"\1 is [REDACTED_PASSWORD]"),
    ("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    ("card", re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b"), "[REDACTED_CARD]"),
    ("phone", re.compile(r"(?<!\d)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]\d{3}[\s.-]\d{4}(?!\d)"), "[REDACTED_PHONE]"),
    ("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
]


def redact_pii(text: str, *, include_emails: bool = True) -> RedactionResult:
    """Mask sensitive secrets and PII categories while preserving operational text."""
    if not text:
        return RedactionResult(redacted_text="", count=0, categories=[])
    result = text
    total = 0
    cats: list[str] = []
    for category, pattern, replacement in _PATTERNS:
        if category == "email" and not include_emails:
            continue
        result, n = pattern.subn(replacement, result)
        if n > 0:
            total += n
            cats.append(category)
    if total > 0:
        metrics.inc("voxora_pii_redactions_total", total)
    return RedactionResult(redacted_text=result, count=total, categories=cats)

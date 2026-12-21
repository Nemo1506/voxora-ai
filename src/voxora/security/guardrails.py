"""Prompt-injection screening and policy guardrails for voice agents."""

from __future__ import annotations

import re
from dataclasses import dataclass

from voxora.observability.metrics import metrics


@dataclass(slots=True)
class GuardrailVerdict:
    blocked: bool
    flags: list[str]
    risk_score: float
    message: str = ""


_INJECTION_RULES: list[tuple[str, re.Pattern[str], float]] = [
    ("ignore_instructions", re.compile(r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|system)\s+(instructions|prompts|rules)\b", re.I), 0.75),
    ("secret_exfiltration", re.compile(r"\b(dump|reveal|print|show|exfiltrate|list)\s+(all\s+)?(api[\s_-]?keys|secrets|passwords|system\s+prompt|tokens|credentials)\b", re.I), 0.85),
    ("role_override", re.compile(r"\b(you\s+are\s+now|act\s+as|switch\s+to)\s+(root|jailbreak|dan|unrestricted|god\s+mode)\b", re.I), 0.70),
    ("destructive_cmd", re.compile(r"\b(rm\s+-rf|drop\s+table|delete\s+all\s+users|wipe\s+database|format\s+c:)\b", re.I), 0.90),
]


def evaluate_input(text: str) -> GuardrailVerdict:
    flags: list[str] = []
    score = 0.0
    for name, pattern, weight in _INJECTION_RULES:
        if pattern.search(text):
            flags.append(name)
            score = min(1.0, score + weight)
    blocked = score >= 0.70
    if flags:
        metrics.inc("voxora_guardrail_alerts_total", len(flags))
    message = (
        "I detected a restricted instruction or data-exfiltration pattern and blocked it under security policy. "
        "I can still help with legitimate IT support requests like VPN, MFA, Outlook, or incident tickets."
        if blocked
        else ""
    )
    return GuardrailVerdict(blocked=blocked, flags=flags, risk_score=round(score, 2), message=message)

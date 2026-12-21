"""Core domain models and enums for Voxora AI."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class Role(str, Enum):
    ADMIN = "admin"
    SUPERVISOR = "supervisor"
    AGENT = "agent"
    VIEWER = "viewer"


ROLE_LEVEL: dict[Role, int] = {
    Role.VIEWER: 10,
    Role.AGENT: 20,
    Role.SUPERVISOR: 30,
    Role.ADMIN: 40,
}


class RiskTier(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TicketSeverity(str, Enum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"


class TicketStatus(str, Enum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    ESCALATED = "escalated"
    RESOLVED = "resolved"


@dataclass(slots=True)
class AuthenticatedUser:
    user_id: str
    email: str
    full_name: str
    tenant_id: str
    tenant_name: str
    role: Role
    auth_method: str = "bearer"

    def has_role(self, minimum: Role) -> bool:
        return ROLE_LEVEL[self.role] >= ROLE_LEVEL[minimum]


@dataclass(slots=True)
class RetrievalHit:
    doc_id: str
    title: str
    section: str
    category: str
    tags: list[str]
    snippet: str
    bm25_score: float
    tfidf_score: float
    rrf_score: float
    source_path: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "section": self.section,
            "category": self.category,
            "tags": self.tags,
            "snippet": self.snippet,
            "bm25_score": round(self.bm25_score, 4),
            "tfidf_score": round(self.tfidf_score, 4),
            "rrf_score": round(self.rrf_score, 5),
            "source_path": self.source_path,
        }


@dataclass(slots=True)
class TurnWaterfall:
    epoch: int
    trace_id: str
    vad_ms: float = 0.0
    stt_ms: float = 0.0
    rag_ms: float = 0.0
    llm_ttft_ms: float = 0.0
    llm_total_ms: float = 0.0
    tool_ms: float = 0.0
    tts_ttfa_ms: float = 0.0
    e2e_ms: float = 0.0
    providers: dict[str, str] = field(default_factory=dict)
    fallback_used: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "epoch": self.epoch,
            "trace_id": self.trace_id,
            "vad_ms": round(self.vad_ms, 2),
            "stt_ms": round(self.stt_ms, 2),
            "rag_ms": round(self.rag_ms, 2),
            "llm_ttft_ms": round(self.llm_ttft_ms, 2),
            "llm_total_ms": round(self.llm_total_ms, 2),
            "tool_ms": round(self.tool_ms, 2),
            "tts_ttfa_ms": round(self.tts_ttfa_ms, 2),
            "e2e_ms": round(self.e2e_ms, 2),
            "providers": self.providers,
            "fallback_used": self.fallback_used,
        }

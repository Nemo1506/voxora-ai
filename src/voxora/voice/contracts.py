"""Hexagonal Architecture Ports (Protocols) for swappable STT, LLM, and TTS adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Protocol


@dataclass(slots=True)
class STTResult:
    text: str
    provider: str
    language: str = "en"
    confidence: float = 0.95


@dataclass(slots=True)
class LLMStreamEvent:
    kind: str  # "text" | "tool_call" | "done"
    text: str = ""
    tool_name: str = ""
    tool_args: dict[str, Any] = field(default_factory=dict)
    provider: str = ""


@dataclass(slots=True)
class TTSChunk:
    data: bytes
    mime_type: str
    provider: str


class STTEngine(Protocol):
    name: str

    async def transcribe(self, pcm16: bytes, sample_rate: int = 16000) -> STTResult:
        ...


class LLMEngine(Protocol):
    name: str

    def stream_turn(
        self,
        *,
        user_text: str,
        history: list[dict[str, str]],
        rag_hits: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        tenant_id: str,
        user_email: str,
    ) -> AsyncIterator[LLMStreamEvent]:
        ...


class TTSEngine(Protocol):
    name: str

    async def synthesize(self, text: str) -> TTSChunk:
        ...

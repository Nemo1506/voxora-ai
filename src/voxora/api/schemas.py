"""Pydantic request/response schemas for Voxora AI REST API."""

from __future__ import annotations

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=1)


class CreateSessionRequest(BaseModel):
    caller_email: str | None = None
    channel: str = "web-voice"


class CreateTicketRequest(BaseModel):
    title: str = Field(..., min_length=4, max_length=160)
    description: str = Field(..., min_length=4)
    severity: str = Field(default="P3", pattern="^P[1-4]$")
    category: str = "general"
    caller_email: str | None = None
    kb_refs: list[str] = Field(default_factory=list)


class UpdateTicketRequest(BaseModel):
    status: str | None = Field(default=None, pattern="^(open|in_progress|escalated|resolved)$")
    assigned_queue: str | None = None
    rca_draft: str | None = None


class KBSearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    top_k: int = Field(default=5, ge=1, le=10)
    category: str | None = None


class KBIngestRequest(BaseModel):
    doc_id: str = Field(..., min_length=2, max_length=64, pattern="^[a-z0-9-]+$")
    title: str = Field(..., min_length=4, max_length=140)
    category: str = Field(default="general")
    tags: list[str] = Field(default_factory=list)
    content: str = Field(..., min_length=10)


class FaultInjectRequest(BaseModel):
    count: int = Field(default=2, ge=1, le=10)
    trip_immediately: bool = True


class ProviderConfigRequest(BaseModel):
    stt: str | None = None
    llm: str | None = None
    tts: str | None = None
    gemini_api_key: str | None = None


class PIITestRequest(BaseModel):
    text: str
    include_emails: bool = True

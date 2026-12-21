"""Gemini LLM Adapter using the current google-genai Interactions API (gemini-4-hydrogen)."""

from __future__ import annotations

import asyncio
from typing import Any, AsyncIterator

from voxora.voice.contracts import LLMStreamEvent


class GeminiLLMAdapter:
    """Streams responses and function calls via Gemini Interactions API."""

    name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-4-hydrogen") -> None:
        self.api_key = api_key
        self.model = model
        self.name = f"gemini:{model}"

    def _build_prompt(self, user_text: str, history: list[dict[str, str]], rag_hits: list[dict[str, Any]]) -> str:
        kb_block = "\n".join(
            f"- [{h['doc_id']}] {h['title']} ({h['section']}): {h['snippet']}" for h in rag_hits[:4]
        ) or "No matching runbooks."
        hist_block = "\n".join(f"{m['role'].upper()}: {m['content']}" for m in history[-6:]) or "None"
        return (
            "You are Voxora AI, a polite, concise enterprise e-commerce customer support voice agent. "
            "Respond in 2-4 spoken-friendly sentences grounded strictly in the retrieved store policies. "
            "Always authenticate the customer (email + 4-digit PIN or phone last-4) before reading or modifying order records. "
            "Never echo PINs, passwords, or payment secrets aloud.\n\n"
            f"RETRIEVED POLICIES:\n{kb_block}\n\n"
            f"RECENT HISTORY:\n{hist_block}\n\n"
            f"CUSTOMER: {user_text}"
        )

    async def stream_turn(
        self,
        *,
        user_text: str,
        history: list[dict[str, str]],
        rag_hits: list[dict[str, Any]],
        tool_schemas: list[dict[str, Any]],
        tenant_id: str,
        user_email: str,
    ) -> AsyncIterator[LLMStreamEvent]:
        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY is not configured.")

        from google import genai

        client = genai.Client(api_key=self.api_key)
        prompt = self._build_prompt(user_text, history, rag_hits)

        def _fetch_stream():
            return list(
                client.interactions.create(
                    model=self.model,
                    input=prompt,
                    tools=tool_schemas,
                    stream=True,
                )
            )

        events = await asyncio.to_thread(_fetch_stream)
        for event in events:
            etype = getattr(event, "event_type", "")
            if etype == "step.delta":
                delta = getattr(event, "delta", None)
                if delta and getattr(delta, "type", "") == "text" and getattr(delta, "text", ""):
                    yield LLMStreamEvent(kind="text", text=delta.text, provider=self.name)
            elif etype == "step.start":
                step = getattr(event, "step", None)
                if step and getattr(step, "type", "") == "function_call":
                    args = getattr(step, "arguments", {}) or {}
                    if isinstance(args, dict):
                        yield LLMStreamEvent(
                            kind="tool_call",
                            tool_name=getattr(step, "name", ""),
                            tool_args=args,
                            provider=self.name,
                        )
        yield LLMStreamEvent(kind="done", provider=self.name)

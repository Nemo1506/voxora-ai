"""OpenAI-compatible SSE streaming LLM adapter (Ollama, vLLM, OpenAI, Groq)."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from voxora.voice.contracts import LLMStreamEvent


class OpenAICompatibleAdapter:
    def __init__(self, base_url: str, api_key: str, model: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.name = f"openai-compat:{model or 'unset'}"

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
        if not self.base_url or not self.model:
            raise RuntimeError("OPENAI_COMPAT_BASE_URL and OPENAI_COMPAT_MODEL must be set.")

        kb_block = "\n".join(f"- [{h['doc_id']}] {h['title']}: {h['snippet']}" for h in rag_hits[:4])
        messages = [
            {
                "role": "system",
                "content": (
                    "You are Voxora AI, a concise enterprise IT Helpdesk Voice Copilot. "
                    "Answer in 2-4 crisp spoken-friendly sentences grounded in the provided runbooks.\n\n"
                    f"RUNBOOKS:\n{kb_block}"
                ),
            }
        ]
        for h in history[-6:]:
            messages.append({"role": h["role"], "content": h["content"]})
        messages.append({"role": "user", "content": user_text})

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "temperature": 0.2,
        }
        async with httpx.AsyncClient(timeout=30.0) as client:
            async with client.stream("POST", f"{self.base_url}/chat/completions", headers=headers, json=payload) as resp:
                if resp.status_code >= 400:
                    raise RuntimeError(f"OpenAI-compatible endpoint returned HTTP {resp.status_code}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data_str)
                        delta = chunk["choices"][0]["delta"].get("content", "")
                        if delta:
                            yield LLMStreamEvent(kind="text", text=delta, provider=self.name)
                    except (KeyError, IndexError, json.JSONDecodeError):
                        continue
        yield LLMStreamEvent(kind="done", provider=self.name)

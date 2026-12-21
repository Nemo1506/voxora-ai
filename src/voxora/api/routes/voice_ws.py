"""Full-duplex WebSocket voice gateway (/ws/voice/{session_id})."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from voxora.api.deps import resolve_user
from voxora.domain.exceptions import AuthError
from voxora.domain.models import Role
from voxora.observability.metrics import metrics
from voxora.observability.tracing import new_trace_id
from voxora.voice.pipeline import VoiceSessionOrchestrator

router = APIRouter()


@router.websocket("/ws/voice/{session_id}")
async def voice_ws(websocket: WebSocket, session_id: str) -> None:
    container = websocket.app.state.container
    token = websocket.query_params.get("token")
    api_key = websocket.query_params.get("api_key") or websocket.headers.get("x-api-key")
    auth_header = websocket.headers.get("authorization")

    try:
        user = resolve_user(container, authorization=auth_header, x_api_key=api_key, token_query=token)
    except AuthError as exc:
        await websocket.close(code=4401, reason=str(exc))
        return

    if not user.has_role(Role.AGENT):
        await websocket.close(code=4403, reason="Agent role or higher required for live voice sessions.")
        return

    await websocket.accept()
    send_lock = asyncio.Lock()
    metrics.inc("voxora_active_ws_sessions", 1.0)

    async def emit_json(payload: dict) -> None:
        async with send_lock:
            try:
                await websocket.send_text(json.dumps(payload, ensure_ascii=False))
            except Exception:
                pass

    async def emit_bytes(data: bytes) -> None:
        async with send_lock:
            try:
                await websocket.send_bytes(data)
            except Exception:
                pass

    orchestrator = VoiceSessionOrchestrator(
        session_id=session_id,
        user=user,
        db=container.db,
        audit=container.audit,
        retriever=container.retriever,
        tools=container.tools,
        providers=container.providers,
        event_bus=container.event_bus,
        emit_json=emit_json,
        emit_bytes=emit_bytes,
        redact_pii_enabled=container.settings.redact_pii_default,
        speak_enabled=True,
        orchestrator=container.orchestrator,
        session_cache=container.session_cache,
    )

    audio_mode = "vad"
    await emit_json(
        {
            "type": "session.ready",
            "session_id": session_id,
            "tenant_id": user.tenant_id,
            "user_email": user.email,
            "providers": container.providers.status()["active_adapters"],
            "trace_id": new_trace_id(),
        }
    )

    try:
        while True:
            msg = await websocket.receive()
            if msg.get("type") == "websocket.disconnect":
                break
            raw_bytes = msg.get("bytes")
            if raw_bytes is not None:
                await orchestrator.handle_audio_frame(raw_bytes, mode=audio_mode)
                continue
            raw_text = msg.get("text")
            if not raw_text:
                continue
            try:
                data = json.loads(raw_text)
            except json.JSONDecodeError:
                await emit_json({"type": "error", "code": "bad_json", "message": "Invalid JSON control frame.", "recoverable": True})
                continue

            mtype = data.get("type", "")
            if mtype == "ping":
                await emit_json({"type": "pong", "ts": data.get("ts")})
            elif mtype == "audio.start":
                audio_mode = "ptt" if data.get("mode") == "ptt" else "vad"
                orchestrator.vad.reset()
            elif mtype == "audio.end":
                await orchestrator.flush_ptt_audio()
            elif mtype == "control.interrupt":
                await orchestrator.interrupt(reason="client_barge_in")
            elif mtype == "control.config":
                if "redact_pii" in data:
                    orchestrator.redact_pii_enabled = bool(data["redact_pii"])
                if "speak" in data:
                    orchestrator.speak_enabled = bool(data["speak"])
                if data.get("llm_provider"):
                    container.providers.configure(llm=str(data["llm_provider"]))
                if data.get("tts_provider"):
                    container.providers.configure(tts=str(data["tts_provider"]))
                await emit_json({"type": "config.updated", "redact_pii": orchestrator.redact_pii_enabled, "speak": orchestrator.speak_enabled})
            elif mtype == "text.input":
                text = str(data.get("text", "")).strip()
                if "speak" in data:
                    orchestrator.speak_enabled = bool(data["speak"])
                if text:
                    await orchestrator.start_text_turn(text)
            else:
                await emit_json({"type": "error", "code": "unknown_type", "message": f"Unknown message type '{mtype}'.", "recoverable": True})
    except WebSocketDisconnect:
        pass
    finally:
        metrics.inc("voxora_active_ws_sessions", -1.0)
        if orchestrator._active_task and not orchestrator._active_task.done():
            orchestrator._active_task.cancel()

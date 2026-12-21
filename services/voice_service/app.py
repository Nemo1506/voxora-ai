"""Voice Service (Port 8002) — full-duplex audio streaming, VAD, STT, TTS & LiveKit tokens."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from fastapi import Depends, FastAPI, Query

from voxora.api.deps import get_current_user, require_role
from voxora.api.main import build_container
from voxora.api.routes import health, sessions, voice_ws
from voxora.config import Settings
from voxora.domain.models import AuthenticatedUser, Role
from voxora.infra.livekit_adapter import create_livekit_access_token

settings = Settings.from_env()
settings.embedded_worker = False
container = build_container(settings)

app = FastAPI(title="Voxora AI — Voice Service", version=settings.version)
app.state.container = container
app.include_router(health.router)
app.include_router(sessions.router)
app.include_router(voice_ws.router)


@app.post("/api/v1/livekit/token", tags=["voice"])
def livekit_token(room: str = Query(default="voxora-support-room"), user: AuthenticatedUser = Depends(require_role(Role.AGENT))) -> dict:
    tok = create_livekit_access_token(
        api_key=settings.livekit_api_key or "devkey_voxora",
        api_secret=settings.livekit_api_secret or settings.secret_key,
        room=room,
        identity=user.user_id,
        name=user.full_name,
    )
    return {"room": room, "token": tok, "livekit_url": settings.livekit_url or "wss://livekit.local:7880"}


@app.get("/api/v1/voice/providers", tags=["voice"])
def providers(_: AuthenticatedUser = Depends(get_current_user)) -> dict:
    return container.providers.status()

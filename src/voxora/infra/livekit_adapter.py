"""WebRTC / LiveKit room token minting & transport config adapter."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def create_livekit_access_token(
    *,
    api_key: str,
    api_secret: str,
    room: str,
    identity: str,
    name: str,
    ttl_s: int = 3600,
) -> str:
    """Create a standard LiveKit-compatible HS256 JWT grant for WebRTC room join."""
    now = int(time.time())
    header = _b64url(json.dumps({"alg": "HS256", "typ": "JWT"}).encode("utf-8"))
    payload = _b64url(
        json.dumps(
            {
                "iss": api_key,
                "sub": identity,
                "name": name,
                "nbf": now - 5,
                "exp": now + ttl_s,
                "video": {
                    "room": room,
                    "roomJoin": True,
                    "canPublish": True,
                    "canSubscribe": True,
                    "canPublishData": True,
                },
            }
        ).encode("utf-8")
    )
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = _b64url(hmac.new(api_secret.encode("utf-8"), signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def livekit_status(url: str, api_key: str, api_secret: str) -> dict[str, Any]:
    configured = bool(url and api_key and api_secret)
    return {
        "backend": "livekit-webrtc" if configured else "websocket-pcm16-fallback",
        "livekit_url": url or None,
        "configured": configured,
    }

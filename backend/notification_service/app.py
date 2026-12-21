"""Notification Service (Port 8008) — email, SMS, escalation & Kafka notification events."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from voxora.api.deps import get_current_user, require_role
from voxora.api.main import build_container
from voxora.api.routes import health, tickets
from voxora.config import Settings
from voxora.domain.models import AuthenticatedUser, Role
from voxora.observability.tracing import new_trace_id

settings = Settings.from_env()
settings.embedded_worker = False
container = build_container(settings)

app = FastAPI(title="Voxora AI — Notification Service", version=settings.version)
app.state.container = container
app.include_router(health.router)
app.include_router(tickets.router)


class SendNotificationRequest(BaseModel):
    channel: str = Field(default="email", pattern="^(email|sms|slack|pagerduty)$")
    recipient: str = Field(..., min_length=3)
    message: str = Field(..., min_length=3)


@app.get("/api/v1/notifications/outbox", tags=["notifications"])
def outbox(_: AuthenticatedUser = Depends(get_current_user)) -> dict:
    return container.worker.notification_worker.snapshot()


@app.post("/api/v1/notifications/send", tags=["notifications"])
def send_notification(req: SendNotificationRequest, user: AuthenticatedUser = Depends(require_role(Role.AGENT))) -> dict:
    eid = container.event_bus.publish(
        "ticket.created",
        user.tenant_id,
        new_trace_id(),
        {"channel": req.channel, "recipient": req.recipient, "message": req.message},
    )
    return {"queued": True, "event_id": eid, "channel": req.channel}

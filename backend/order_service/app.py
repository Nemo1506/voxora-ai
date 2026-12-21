"""Order Service (Port 8006) — order lookup, address eligibility policy, updates, returns & cancels."""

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
from voxora.api.routes import health, orders
from voxora.config import Settings
from voxora.domain.models import AuthenticatedUser, Role

settings = Settings.from_env()
settings.embedded_worker = False
container = build_container(settings)

app = FastAPI(title="Voxora AI — Order Service", version=settings.version)
app.state.container = container
app.include_router(health.router)
app.include_router(orders.router)


class AddressUpdateBody(BaseModel):
    customer_id: str
    new_address: str = Field(..., min_length=8, max_length=240)


@app.get("/api/v1/orders/{order_id}/eligibility", tags=["orders"])
def address_eligibility(order_id: str, customer_id: str, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    return container.order_service.check_address_change_eligibility(user.tenant_id, customer_id, order_id)


@app.patch("/api/v1/orders/{order_id}/address", tags=["orders"])
def update_address(order_id: str, body: AddressUpdateBody, user: AuthenticatedUser = Depends(require_role(Role.AGENT))) -> dict:
    return container.order_service.update_delivery_address(user.tenant_id, body.customer_id, order_id, body.new_address)

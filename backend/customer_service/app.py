"""Customer Service (Port 8005) — customer profiles, loyalty tiers & identity verification."""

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
from voxora.api.routes import health
from voxora.config import Settings
from voxora.domain.models import AuthenticatedUser, Role

settings = Settings.from_env()
settings.embedded_worker = False
container = build_container(settings)

app = FastAPI(title="Voxora AI — Customer Service", version=settings.version)
app.state.container = container
app.include_router(health.router)


class VerifyCustomerRequest(BaseModel):
    email: str = Field(..., min_length=3)
    verification_code: str = Field(..., min_length=4, max_length=8)


@app.get("/api/v1/customers", tags=["customers"])
def list_customers(user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    return {"customers": container.customer_service.list_customers(user.tenant_id)}


@app.post("/api/v1/customers/verify", tags=["customers"])
def verify_customer(req: VerifyCustomerRequest, user: AuthenticatedUser = Depends(require_role(Role.AGENT))) -> dict:
    return container.customer_service.authenticate(user.tenant_id, req.email, req.verification_code)

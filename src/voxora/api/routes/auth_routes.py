"""Authentication and tenant management routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from voxora.api.deps import AppContainer, get_container, get_current_user, require_role
from voxora.api.schemas import LoginRequest
from voxora.domain.exceptions import ValidationError
from voxora.domain.models import AuthenticatedUser, Role, utc_now_iso
from voxora.storage.seed import hash_password

router = APIRouter(prefix="/api/v1", tags=["auth"])


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=2, max_length=120)
    tenant_id: str = Field(default="novamart")
    role: str = Field(default="agent", pattern="^(viewer|agent)$")


@router.post("/auth/register", status_code=201)
def register(req: RegisterRequest, container: AppContainer = Depends(get_container)) -> dict:
    email = req.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise ValidationError("Invalid email address format.")
    tenant = container.db.fetch_one("SELECT tenant_id, name FROM tenants WHERE tenant_id = ?", (req.tenant_id,))
    if not tenant:
        raise ValidationError(f"Unknown tenant '{req.tenant_id}'.")
    existing = container.db.fetch_one("SELECT user_id FROM users WHERE lower(email) = ?", (email,))
    if existing:
        raise ValidationError("An account with this email already exists.", status_code=409, code="email_exists")

    uid = f"u-{uuid.uuid4().hex[:10]}"
    role = Role(req.role)
    container.db.execute(
        "INSERT INTO users (user_id, tenant_id, email, full_name, role, password_hash, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (uid, tenant["tenant_id"], email, req.full_name.strip(), role.value, hash_password(req.password), utc_now_iso()),
    )
    user = AuthenticatedUser(user_id=uid, email=email, full_name=req.full_name.strip(), tenant_id=tenant["tenant_id"], tenant_name=tenant["name"], role=role, auth_method="register")
    token = container.auth.issue_token(user)
    container.audit.append(tenant_id=user.tenant_id, actor=email, action="auth.register", resource=uid, risk_tier="low", outcome="allowed", details={"role": role.value})
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {"user_id": uid, "email": email, "full_name": user.full_name, "tenant_id": user.tenant_id, "tenant_name": user.tenant_name, "role": role.value},
    }


@router.post("/auth/login")
def login(req: LoginRequest, container: AppContainer = Depends(get_container)) -> dict:
    user = container.auth.authenticate_credentials(req.email, req.password)
    token = container.auth.issue_token(user)
    container.audit.append(
        tenant_id=user.tenant_id,
        actor=user.email,
        action="auth.login",
        resource=user.user_id,
        risk_tier="low",
        outcome="allowed",
        details={"method": "password"},
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "user_id": user.user_id,
            "email": user.email,
            "full_name": user.full_name,
            "tenant_id": user.tenant_id,
            "tenant_name": user.tenant_name,
            "role": user.role.value,
        },
    }


@router.get("/auth/me")
def me(user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    return {
        "user_id": user.user_id,
        "email": user.email,
        "full_name": user.full_name,
        "tenant_id": user.tenant_id,
        "tenant_name": user.tenant_name,
        "role": user.role.value,
        "auth_method": user.auth_method,
    }


@router.get("/tenants")
def list_tenants(
    _: AuthenticatedUser = Depends(require_role(Role.ADMIN)),
    container: AppContainer = Depends(get_container),
) -> dict:
    rows = container.db.fetch_all("SELECT tenant_id, name, slug, sla_target_min, created_at FROM tenants ORDER BY tenant_id")
    return {"tenants": rows}

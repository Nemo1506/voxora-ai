"""Dependency container and authentication/RBAC FastAPI dependencies."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Depends, Header, Query, Request

from voxora.config import Settings
from voxora.distributed.event_bus import EventBus
from voxora.distributed.rate_limiter import TenantRateLimiter
from voxora.distributed.worker import AsyncWorker
from voxora.domain.exceptions import AuthError, ForbiddenError
from voxora.domain.models import AuthenticatedUser, Role
from voxora.infra.qdrant_store import VectorStore
from voxora.infra.redis_cache import SessionCache
from voxora.orchestrator.graph import VoxoraOrchestrator
from voxora.rag.hybrid_retriever import HybridRetriever
from voxora.security.audit import AuditLogger
from voxora.security.auth import AuthService
from voxora.services.customer_service import CustomerService
from voxora.services.order_service import OrderService
from voxora.services.support_service import SupportService
from voxora.storage.database import Database
from voxora.tools.registry import ToolRegistry
from voxora.voice.factory import ProviderSuite


@dataclass(slots=True)
class AppContainer:
    settings: Settings
    db: Database
    auth: AuthService
    audit: AuditLogger
    retriever: HybridRetriever
    vector_store: VectorStore
    session_cache: SessionCache
    orchestrator: VoxoraOrchestrator
    order_service: OrderService
    customer_service: CustomerService
    support_service: SupportService
    tools: ToolRegistry
    providers: ProviderSuite
    event_bus: EventBus
    rate_limiter: TenantRateLimiter
    worker: AsyncWorker


def get_container(request: Request) -> AppContainer:
    return request.app.state.container


def resolve_user(
    container: AppContainer,
    authorization: str | None = None,
    x_api_key: str | None = None,
    token_query: str | None = None,
) -> AuthenticatedUser:
    raw_token = None
    if authorization and authorization.lower().startswith("bearer "):
        raw_token = authorization[7:].strip()
    elif token_query:
        raw_token = token_query.strip()

    if raw_token:
        return container.auth.verify_token(raw_token)
    if x_api_key:
        return container.auth.authenticate_api_key(x_api_key)
    raise AuthError("Missing bearer token or X-API-Key header.")


def get_current_user(
    request: Request,
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    token: str | None = Query(default=None),
) -> AuthenticatedUser:
    container = get_container(request)
    user = resolve_user(container, authorization=authorization, x_api_key=x_api_key, token_query=token)
    container.rate_limiter.check(user.tenant_id)
    return user


def require_role(minimum: Role):
    def _dep(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if not user.has_role(minimum):
            raise ForbiddenError(f"Requires role '{minimum.value}' or higher (current: '{user.role.value}').")
        return user

    return _dep

"""Health, readiness, Prometheus /metrics, and system status routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from voxora.api.deps import AppContainer, get_container, get_current_user
from voxora.domain.models import AuthenticatedUser
from voxora.observability.metrics import metrics

router = APIRouter()


@router.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "service": "voxora"}


SERVICE_REGISTRY = [
    {"name": "API Gateway", "id": "api-gateway", "port": 8080, "entrypoint": "services/api_gateway/app.py", "responsibility": "Routes requests and validates access"},
    {"name": "Auth Service", "id": "auth-service", "port": 8001, "entrypoint": "services/auth_service/app.py", "responsibility": "Login, JWT and permissions"},
    {"name": "Voice Service", "id": "voice-service", "port": 8002, "entrypoint": "services/voice_service/app.py", "responsibility": "Audio streaming and transcription"},
    {"name": "AI Orchestrator", "id": "ai-orchestrator", "port": 8003, "entrypoint": "services/ai_orchestrator/app.py", "responsibility": "LangGraph workflows"},
    {"name": "RAG Service", "id": "rag-service", "port": 8004, "entrypoint": "services/rag_service/app.py", "responsibility": "Document ingestion and retrieval"},
    {"name": "Customer Service", "id": "customer-service", "port": 8005, "entrypoint": "services/customer_service/app.py", "responsibility": "Customer information"},
    {"name": "Order Service", "id": "order-service", "port": 8006, "entrypoint": "services/order_service/app.py", "responsibility": "Order lookup and updates"},
    {"name": "Analytics Service", "id": "analytics-service", "port": 8007, "entrypoint": "services/analytics_service/app.py", "responsibility": "Conversation analysis"},
    {"name": "Notification Service", "id": "notification-service", "port": 8008, "entrypoint": "services/notification_service/app.py", "responsibility": "Email and notification events"},
]


@router.get("/api/v1/services/registry")
def services_registry() -> dict:
    return {"count": len(SERVICE_REGISTRY), "services": SERVICE_REGISTRY}


@router.get("/readyz")
def readyz(container: AppContainer = Depends(get_container)) -> dict:
    db_ok = container.db.ping()
    kb_count = len(container.retriever.list_documents())
    bus_stats = container.event_bus.stats()
    return {
        "status": "ready" if db_ok else "degraded",
        "database": db_ok,
        "kb_documents": kb_count,
        "event_bus_backend": bus_stats.get("backend"),
        "queue_pending": bus_stats.get("counts", {}).get("pending", 0),
    }


@router.get("/metrics")
def prometheus_metrics() -> Response:
    return Response(content=metrics.render_prometheus(), media_type="text/plain; version=0.0.4; charset=utf-8")


@router.get("/api/v1/system/status")
def system_status(
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    services = container.db.fetch_all(
        "SELECT service_id, display_name, status, latency_ms, incident_note FROM service_status WHERE tenant_id = ? ORDER BY service_id",
        (user.tenant_id,),
    )
    rollups = container.db.fetch_all(
        "SELECT metric_key, metric_value, updated_at FROM analytics_rollups WHERE tenant_id = ?",
        (user.tenant_id,),
    )
    return {
        "app": container.settings.app_name,
        "version": container.settings.version,
        "tenant": {"tenant_id": user.tenant_id, "name": user.tenant_name},
        "providers": container.providers.status(),
        "services": services,
        "rollups": {r["metric_key"]: r["metric_value"] for r in rollups},
        "latencies": metrics.snapshot_latencies(),
        "worker": {
            "embedded": container.settings.embedded_worker,
            "worker_id": container.worker.worker_id,
            "processed_this_process": container.worker.processed_count,
        },
        "kb_documents": len(container.retriever.list_documents(user.tenant_id)),
    }

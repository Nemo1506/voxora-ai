"""Admin, Audit Hash-Chain Verification, PII Testing, and Distributed Telemetry routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from voxora.api.deps import AppContainer, get_container, get_current_user, require_role
from voxora.api.schemas import FaultInjectRequest, PIITestRequest, ProviderConfigRequest
from voxora.domain.exceptions import NotFoundError
from voxora.domain.models import AuthenticatedUser, Role
from voxora.infra.livekit_adapter import create_livekit_access_token, livekit_status
from voxora.observability.metrics import metrics
from voxora.observability.tracing import new_trace_id, span_recorder
from voxora.security.pii import redact_pii

router = APIRouter(prefix="/api/v1", tags=["admin"])


@router.get("/audit")
def list_audit(
    limit: int = Query(default=100, ge=1, le=500),
    user: AuthenticatedUser = Depends(require_role(Role.VIEWER)),
    container: AppContainer = Depends(get_container),
) -> dict:
    return {"entries": container.audit.query(user.tenant_id, limit=limit)}


@router.get("/audit/verify")
def verify_audit_chain(
    _: AuthenticatedUser = Depends(require_role(Role.VIEWER)),
    container: AppContainer = Depends(get_container),
) -> dict:
    return container.audit.verify_chain()


@router.get("/evaluations/latest")
def latest_evaluation_report(_: AuthenticatedUser = Depends(get_current_user)) -> dict:
    """Expose the latest reproducible 8-metric AI evaluation report directly via API."""
    import json
    from pathlib import Path

    report_path = Path("evals/report.json")
    if not report_path.exists():
        return {"available": False, "message": "Run `python evals/run_evals.py` to generate report.json."}
    return {"available": True, "report": json.loads(report_path.read_text(encoding="utf-8"))}


@router.post("/security/pii-test")
def test_pii_redaction(
    req: PIITestRequest,
    _: AuthenticatedUser = Depends(get_current_user),
) -> dict:
    res = redact_pii(req.text, include_emails=req.include_emails)
    return {
        "redacted_text": res.redacted_text,
        "count": res.count,
        "categories": res.categories,
    }


@router.get("/distributed/state")
def distributed_state(
    user: AuthenticatedUser = Depends(get_current_user),
    container: AppContainer = Depends(get_container),
) -> dict:
    webhooks = container.db.fetch_all(
        "SELECT delivery_id, event_id, target_url, status, response_code, created_at FROM webhook_deliveries WHERE tenant_id = ? ORDER BY created_at DESC LIMIT 15",
        (user.tenant_id,),
    )
    return {
        "providers": container.providers.status(),
        "event_bus": container.event_bus.stats(),
        "worker": {
            "embedded": container.settings.embedded_worker,
            "worker_id": container.worker.worker_id,
            "processed_this_process": container.worker.processed_count,
            "specialized_workers": {
                "analytics-worker": {"status": "running", "processed": container.worker.processed_count},
                "notification-worker": container.worker.notification_worker.snapshot(),
                "logging-worker": container.worker.logging_worker.snapshot(),
            },
        },
        "infrastructure": {
            "transport": livekit_status(container.settings.livekit_url, container.settings.livekit_api_key, container.settings.livekit_api_secret),
            "orchestrator": {"engine": "LangGraph-compatible StateGraph", "agents": ["intent_agent", "context_agent", "security_agent", "rag_engine"]},
            "vector_db": {"backend": container.vector_store.backend_name, "collection": container.settings.qdrant_collection},
            "session_cache": {"backend": container.session_cache.backend_name},
            "event_broker": {"backend": container.event_bus.stats().get("backend"), "topics": container.event_bus.stats().get("topics", {})},
            "persistent_db": {"backend": "postgresql" if container.settings.postgres_url else "sqlite-wal"},
        },
        "latencies": metrics.snapshot_latencies(),
        "traces": span_recorder.recent(limit=40),
        "webhooks": webhooks,
    }


@router.post("/distributed/breakers/{stage}/fault")
def inject_breaker_fault(
    stage: str,
    req: FaultInjectRequest,
    user: AuthenticatedUser = Depends(require_role(Role.ADMIN)),
    container: AppContainer = Depends(get_container),
) -> dict:
    breaker = container.providers.breakers.get(stage)
    if not breaker:
        raise NotFoundError(f"Unknown breaker stage '{stage}'.")
    breaker.inject_fault(count=req.count, trip_immediately=req.trip_immediately)
    container.audit.append(
        tenant_id=user.tenant_id,
        actor=user.email,
        action="chaos.inject_fault",
        resource=stage,
        risk_tier="medium",
        outcome="allowed",
        details={"count": req.count, "trip_immediately": req.trip_immediately},
    )
    return {"breaker": breaker.snapshot()}


@router.post("/distributed/breakers/{stage}/reset")
def reset_breaker(
    stage: str,
    user: AuthenticatedUser = Depends(require_role(Role.ADMIN)),
    container: AppContainer = Depends(get_container),
) -> dict:
    breaker = container.providers.breakers.get(stage)
    if not breaker:
        raise NotFoundError(f"Unknown breaker stage '{stage}'.")
    breaker.reset()
    container.audit.append(
        tenant_id=user.tenant_id,
        actor=user.email,
        action="chaos.reset_breaker",
        resource=stage,
        risk_tier="low",
        outcome="allowed",
    )
    return {"breaker": breaker.snapshot()}


@router.post("/distributed/dlq/publish-poison")
def publish_poison_event(
    user: AuthenticatedUser = Depends(require_role(Role.ADMIN)),
    container: AppContainer = Depends(get_container),
) -> dict:
    eid = container.event_bus.publish("poison.test", user.tenant_id, new_trace_id(), {"reason": "DLQ chaos test"})
    return {"event_id": eid, "message": "Poison event published; worker will retry and route to DLQ."}


@router.post("/distributed/dlq/replay")
def replay_dlq(
    user: AuthenticatedUser = Depends(require_role(Role.ADMIN)),
    container: AppContainer = Depends(get_container),
) -> dict:
    replayed = container.event_bus.replay_dlq()
    container.audit.append(
        tenant_id=user.tenant_id,
        actor=user.email,
        action="distributed.dlq_replay",
        resource="domain_events",
        risk_tier="medium",
        outcome="allowed",
        details={"replayed": replayed},
    )
    return {"replayed": replayed}


@router.post("/distributed/providers")
def configure_providers(
    req: ProviderConfigRequest,
    user: AuthenticatedUser = Depends(require_role(Role.ADMIN)),
    container: AppContainer = Depends(get_container),
) -> dict:
    if req.gemini_api_key is not None and req.gemini_api_key.strip():
        container.settings.gemini_api_key = req.gemini_api_key.strip()
    container.providers.configure(stt=req.stt, llm=req.llm, tts=req.tts)
    container.audit.append(
        tenant_id=user.tenant_id,
        actor=user.email,
        action="provider.configure",
        resource="voice_pipeline",
        risk_tier="medium",
        outcome="allowed",
        details={"stt": req.stt, "llm": req.llm, "tts": req.tts},
    )
    return container.providers.status()


@router.post("/livekit/token")
def issue_livekit_token(
    room: str = Query(default="voxora-support-room"),
    user: AuthenticatedUser = Depends(require_role(Role.AGENT)),
    container: AppContainer = Depends(get_container),
) -> dict:
    api_key = container.settings.livekit_api_key or "devkey_voxora"
    api_secret = container.settings.livekit_api_secret or container.settings.secret_key
    token = create_livekit_access_token(
        api_key=api_key,
        api_secret=api_secret,
        room=room,
        identity=user.user_id,
        name=user.full_name,
    )
    return {
        "room": room,
        "livekit_url": container.settings.livekit_url or "wss://livekit.local:7880",
        "token": token,
        "configured": bool(container.settings.livekit_url),
        "fallback_transport": f"/ws/voice/{{session_id}}",
    }

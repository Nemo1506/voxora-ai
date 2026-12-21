"""FastAPI API Gateway factory wiring LiveKit, LangGraph, Qdrant, Services, Kafka & Redis."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from voxora.api.deps import AppContainer
from voxora.api.routes import admin, auth_routes, contracts, health, kb, orders, sessions, tickets, voice_ws
from voxora.config import Settings
from voxora.distributed.rate_limiter import TenantRateLimiter
from voxora.distributed.worker import AsyncWorker
from voxora.domain.exceptions import VoxoraError
from voxora.infra.kafka_bus import create_kafka_compat_bus
from voxora.infra.qdrant_store import create_vector_store
from voxora.infra.redis_cache import create_session_cache
from voxora.observability.logging import configure_logging, get_logger, trace_id_var
from voxora.observability.metrics import metrics
from voxora.observability.tracing import new_trace_id
from voxora.orchestrator.graph import VoxoraOrchestrator
from voxora.rag.corpus import load_kb_corpus
from voxora.rag.hybrid_retriever import HybridRetriever
from voxora.security.audit import AuditLogger
from voxora.security.auth import AuthService
from voxora.services.customer_service import CustomerService
from voxora.services.order_service import OrderService
from voxora.services.support_service import SupportService
from voxora.storage.database import Database
from voxora.storage.seed import seed_database
from voxora.tools.ecommerce_tools import build_ecommerce_tool_registry
from voxora.voice.factory import ProviderSuite

logger = get_logger("voxora.api")


def build_container(settings: Settings) -> AppContainer:
    db = Database(settings.db_path)
    seed_database(db)
    auth = AuthService(db, secret_key=settings.secret_key, token_ttl_s=settings.token_ttl_s)
    audit = AuditLogger(db)
    retriever = HybridRetriever()
    load_kb_corpus(settings.kb_dir, db, retriever)

    # Target architecture infrastructure adapters (with zero-dependency local fallbacks)
    vector_store = create_vector_store(
        retriever,
        qdrant_url=settings.qdrant_url,
        collection=settings.qdrant_collection,
        api_key=settings.qdrant_api_key,
    )
    session_cache = create_session_cache(settings.redis_url)
    orchestrator = VoxoraOrchestrator(vector_store, redact_pii_enabled=settings.redact_pii_default)
    event_bus = create_kafka_compat_bus(
        db,
        bootstrap_servers=settings.kafka_bootstrap_servers,
        max_attempts=settings.max_event_attempts,
    )

    order_service = OrderService(db)
    customer_service = CustomerService(db)
    support_service = SupportService(db)

    tools = build_ecommerce_tool_registry(retriever, on_event=event_bus.publish)
    providers = ProviderSuite(settings)
    rate_limiter = TenantRateLimiter(settings.rate_limit_per_min)
    worker = AsyncWorker(
        db,
        event_bus,
        poll_interval_s=settings.worker_poll_s,
        webhook_url=settings.webhook_url,
        webhook_secret=settings.webhook_secret,
    )
    return AppContainer(
        settings=settings,
        db=db,
        auth=auth,
        audit=audit,
        retriever=retriever,
        vector_store=vector_store,
        session_cache=session_cache,
        orchestrator=orchestrator,
        order_service=order_service,
        customer_service=customer_service,
        support_service=support_service,
        tools=tools,
        providers=providers,
        event_bus=event_bus,
        rate_limiter=rate_limiter,
        worker=worker,
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    configure_logging(cfg.log_level)
    container = build_container(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        worker_task: asyncio.Task[None] | None = None
        if cfg.embedded_worker:
            worker_task = asyncio.create_task(container.worker.run_forever())
        logger.info("Voxora AI API Gateway started", extra={"fields": {"port": cfg.port, "embedded_worker": cfg.embedded_worker}})
        try:
            yield
        finally:
            if worker_task is not None:
                container.worker.stop()
                worker_task.cancel()
                try:
                    await worker_task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(
        title="Voxora AI — Enterprise Autonomous Voice Intelligence Platform",
        version=cfg.version,
        lifespan=lifespan,
    )
    app.state.container = container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        tid = request.headers.get("X-Trace-Id") or new_trace_id()
        trace_id_var.set(tid)
        response = await call_next(request)
        response.headers["X-Trace-Id"] = tid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        metrics.inc("voxora_http_requests_total", labels={"method": request.method, "status": str(response.status_code)})
        return response

    @app.exception_handler(VoxoraError)
    async def error_handler(_: Request, exc: VoxoraError):
        return JSONResponse(status_code=exc.status_code, content={"error": {"code": exc.code, "message": str(exc)}})

    app.include_router(health.router)
    app.include_router(auth_routes.router)
    app.include_router(contracts.router)
    app.include_router(orders.router)
    app.include_router(sessions.router)
    app.include_router(tickets.router)
    app.include_router(kb.router)
    app.include_router(admin.router)
    app.include_router(voice_ws.router)

    web_dir = Path("web")
    if web_dir.exists():
        app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")

        @app.get("/", include_in_schema=False)
        def serve_index():
            return FileResponse(str(web_dir / "index.html"))

    return app

"""AI Orchestrator Service (Port 8003) — 6-Agent LangGraph workflows, routing & retries."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from fastapi import Depends, FastAPI
from pydantic import BaseModel, Field

from voxora.api.deps import get_current_user
from voxora.api.main import build_container
from voxora.api.routes import health
from voxora.config import Settings
from voxora.domain.models import AuthenticatedUser
from voxora.observability.tracing import new_trace_id
from voxora.orchestrator.state import OrchestratorState

settings = Settings.from_env()
settings.embedded_worker = False
container = build_container(settings)

app = FastAPI(title="Voxora AI — AI Orchestrator (LangGraph)", version=settings.version)
app.state.container = container
app.include_router(health.router)


class OrchestrateRequest(BaseModel):
    session_id: str = Field(default="ses-direct")
    text: str = Field(..., min_length=1)
    session_context: dict = Field(default_factory=dict)


@app.get("/api/v1/orchestrator/agents", tags=["orchestrator"])
def list_agents() -> dict:
    return {"engine": "LangGraph-StateGraph", "agents": container.orchestrator.AGENT_NAMES}


@app.post("/api/v1/orchestrator/run", tags=["orchestrator"])
async def run_workflow(req: OrchestrateRequest, user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    state = OrchestratorState(
        session_id=req.session_id,
        tenant_id=user.tenant_id,
        trace_id=new_trace_id(),
        raw_user_text=req.text,
        session_context=req.session_context,
    )
    out = await container.orchestrator.run_turn_analysis(state)
    return {
        "intent": out.intent,
        "confidence": out.intent_confidence,
        "entities": out.extracted_entities,
        "sanitized_text": out.sanitized_text,
        "guardrail_blocked": out.guardrail_blocked,
        "order_route": out.order_route,
        "handoff_required": out.handoff_required,
        "handoff_queue": out.handoff_queue,
        "response_mode": out.response_mode,
        "rag_hits": out.rag_hits,
        "nodes": [n.to_dict() for n in out.node_traces],
    }

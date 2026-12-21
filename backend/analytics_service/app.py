"""Analytics Service (Port 8007) — conversation analysis, sentiment, QA, CSAT & token/cost reports."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from fastapi import Depends, FastAPI

from voxora.api.deps import get_current_user
from voxora.api.main import build_container
from voxora.api.routes import health, orders
from voxora.config import Settings
from voxora.domain.models import AuthenticatedUser

settings = Settings.from_env()
settings.embedded_worker = False
container = build_container(settings)

app = FastAPI(title="Voxora AI — Analytics Service", version=settings.version)
app.state.container = container
app.include_router(health.router)
app.include_router(orders.router)


@app.get("/api/v1/analytics/summary", tags=["analytics"])
def summary(user: AuthenticatedUser = Depends(get_current_user)) -> dict:
    rollups = container.db.fetch_all("SELECT metric_key, metric_value FROM analytics_rollups WHERE tenant_id = ?", (user.tenant_id,))
    return {"tenant_id": user.tenant_id, "rollups": {r["metric_key"]: r["metric_value"] for r in rollups}}

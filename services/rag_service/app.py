"""RAG Service (Port 8004) — PDF/DOCX/MD document ingestion, chunking & Qdrant/Hybrid retrieval."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from fastapi import FastAPI

from voxora.api.main import build_container
from voxora.api.routes import health, kb
from voxora.config import Settings

settings = Settings.from_env()
settings.embedded_worker = False
container = build_container(settings)

app = FastAPI(title="Voxora AI — RAG Service", version=settings.version)
app.state.container = container
app.include_router(health.router)
app.include_router(kb.router)

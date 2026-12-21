"""API Gateway Service (Port 8080) — routes requests and validates access."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from voxora.api.main import create_app

app = create_app()

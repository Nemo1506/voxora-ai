"""One-command launcher for Voxora AI (API + embedded or standalone worker mode)."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

# Ensure src/ is importable without requiring pip install -e .
ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import uvicorn

from voxora.api.main import create_app
from voxora.config import Settings
from voxora.distributed.event_bus import create_event_bus
from voxora.distributed.worker import AsyncWorker
from voxora.observability.logging import configure_logging
from voxora.storage.database import Database
from voxora.storage.seed import seed_database


def main() -> None:
    parser = argparse.ArgumentParser(description="Voxora AI (Voxora) Enterprise Voice AI Platform")
    parser.add_argument("--mode", choices=["all", "api", "worker"], default="all", help="Run API+worker, API only, or standalone worker")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    settings = Settings.from_env()
    if args.host:
        settings.host = args.host
    if args.port:
        settings.port = args.port

    if args.mode == "worker":
        configure_logging(settings.log_level)
        db = Database(settings.db_path)
        seed_database(db)
        bus = create_event_bus(settings.event_bus_backend, db, redis_url=settings.redis_url, max_attempts=settings.max_event_attempts)
        worker = AsyncWorker(db, bus, poll_interval_s=settings.worker_poll_s, webhook_url=settings.webhook_url, webhook_secret=settings.webhook_secret)
        try:
            asyncio.run(worker.run_forever())
        except KeyboardInterrupt:
            worker.stop()
        return

    settings.embedded_worker = args.mode == "all"
    app = create_app(settings)
    uvicorn.run(app, host=settings.host, port=settings.port, log_level=settings.log_level.lower())


if __name__ == "__main__":
    main()

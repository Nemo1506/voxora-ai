"""Launch all 9 independent Voxora AI backend microservices simultaneously."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent

MICROSERVICES = [
    ("auth-service", "services.auth_service.app:app", 8001),
    ("voice-service", "services.voice_service.app:app", 8002),
    ("ai-orchestrator", "services.ai_orchestrator.app:app", 8003),
    ("rag-service", "services.rag_service.app:app", 8004),
    ("customer-service", "services.customer_service.app:app", 8005),
    ("order-service", "services.order_service.app:app", 8006),
    ("analytics-service", "services.analytics_service.app:app", 8007),
    ("notification-service", "services.notification_service.app:app", 8008),
    ("api-gateway", "services.api_gateway.app:app", 8080),
]


def main() -> None:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + str(ROOT)
    procs: list[tuple[str, int, subprocess.Popen]] = []

    print("Starting all 9 Voxora AI microservices...")
    try:
        for name, target, port in MICROSERVICES:
            proc = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", target, "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
                cwd=str(ROOT),
                env=env,
            )
            procs.append((name, port, proc))
            print(f"  -> {name:<22} http://127.0.0.1:{port}  (pid={proc.pid})")
        print("\nPress Ctrl+C to stop all 9 services.")
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nStopping all microservices...")
    finally:
        for _, _, proc in procs:
            proc.terminate()
        for _, _, proc in procs:
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()

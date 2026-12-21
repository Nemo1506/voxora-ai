"""Smoke tests verifying all 9 independent microservices import cleanly and serve /healthz."""

from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

SERVICE_MODULES = [
    "services.api_gateway.app",
    "services.auth_service.app",
    "services.voice_service.app",
    "services.ai_orchestrator.app",
    "services.rag_service.app",
    "services.customer_service.app",
    "services.order_service.app",
    "services.analytics_service.app",
    "services.notification_service.app",
]


class TestNineMicroservices(unittest.TestCase):
    def test_all_nine_services_expose_healthz(self) -> None:
        for mod_name in SERVICE_MODULES:
            mod = importlib.import_module(mod_name)
            client = TestClient(mod.app)
            resp = client.get("/healthz")
            self.assertEqual(resp.status_code, 200, f"{mod_name} failed /healthz")

    def test_service_registry_lists_all_nine(self) -> None:
        mod = importlib.import_module("services.api_gateway.app")
        client = TestClient(mod.app)
        data = client.get("/api/v1/services/registry").json()
        self.assertEqual(data["count"], 9)


if __name__ == "__main__":
    unittest.main()

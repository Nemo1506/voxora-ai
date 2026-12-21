"""End-to-end API integration tests for Voxora AI (auth, RBAC, tenant isolation, orders, WS, audit)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient

from voxora.api.main import create_app
from voxora.config import Settings


class TestAPIIntegration(unittest.TestCase):
    def setUp(self) -> None:
        cfg = Settings(
            db_path=":memory:",
            stt_provider="mock",
            llm_provider="local",
            tts_provider="synth",
            embedded_worker=False,
        )
        self.client = TestClient(create_app(cfg))

    def _login(self, email: str, password: str) -> str:
        r = self.client.post("/api/v1/auth/login", json={"email": email, "password": password})
        self.assertEqual(r.status_code, 200)
        return r.json()["access_token"]

    def test_health_ready_metrics(self) -> None:
        self.assertEqual(self.client.get("/healthz").status_code, 200)
        self.assertEqual(self.client.get("/readyz").json()["status"], "ready")
        self.assertIn("voxora_http_requests_total", self.client.get("/metrics").text)

    def test_tenant_isolation_and_rbac(self) -> None:
        nm_tok = self._login("admin@novamart.com", "Admin@Voxora!")
        vg_tok = self._login("ops@veloxgear.com", "Ops@Voxora!")
        viewer_tok = self._login("audit@novamart.com", "Audit@Voxora!")

        nm_orders = self.client.get("/api/v1/orders", headers={"Authorization": f"Bearer {nm_tok}"}).json()["orders"]
        vg_orders = self.client.get("/api/v1/orders", headers={"Authorization": f"Bearer {vg_tok}"}).json()["orders"]
        self.assertTrue(any(o["order_id"] == "ORD-88421" for o in nm_orders))
        self.assertFalse(any(o["order_id"] == "ORD-88421" for o in vg_orders))
        self.assertTrue(any(o["order_id"] == "ORD-91002" for o in vg_orders))

        r_deny = self.client.post(
            "/api/v1/tickets",
            headers={"Authorization": f"Bearer {viewer_tok}"},
            json={"title": "Should Fail", "description": "Viewer RBAC test", "severity": "P3"},
        )
        self.assertEqual(r_deny.status_code, 403)

    def test_websocket_laptop_turn_and_audit_verify(self) -> None:
        tok = self._login("admin@novamart.com", "Admin@Voxora!")
        with self.client.websocket_connect(f"/ws/voice/ses-ws-voxora?token={tok}") as ws:
            ready = ws.receive_json()
            self.assertEqual(ready["type"], "session.ready")
            ws.send_json({
                "type": "text.input",
                "text": "I ordered a laptop three days ago. Where is my order? And I want to change the delivery address.",
                "speak": True,
            })
            seen_types = set()
            seen_audio = False
            for _ in range(40):
                msg = ws.receive()
                if msg.get("bytes"):
                    seen_audio = True
                    continue
                if msg.get("text"):
                    data = json.loads(msg["text"])
                    seen_types.add(data["type"])
                    if data["type"] == "turn.metrics":
                        break
            self.assertIn("rag.citations", seen_types)
            self.assertIn("llm.final", seen_types)
            self.assertTrue(seen_audio)

        verify = self.client.get("/api/v1/audit/verify", headers={"Authorization": f"Bearer {tok}"}).json()
        self.assertTrue(verify["valid"])


if __name__ == "__main__":
    unittest.main()

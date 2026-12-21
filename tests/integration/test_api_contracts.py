"""End-to-end tests covering all 13 exact Voxora AI REST API contracts."""

from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient

from voxora.api.main import create_app
from voxora.config import Settings


class TestAPIContracts(unittest.TestCase):
    def setUp(self) -> None:
        cfg = Settings(db_path=":memory:", stt_provider="mock", llm_provider="local", tts_provider="synth", embedded_worker=False)
        self.client = TestClient(create_app(cfg))

    def test_all_13_contracts_end_to_end(self) -> None:
        # 1. POST /api/v1/auth/register
        reg = self.client.post(
            "/api/v1/auth/register",
            json={"email": "new.agent@novamart.com", "password": "StrongPassword!1", "full_name": "New Agent", "tenant_id": "novamart", "role": "agent"},
        )
        self.assertEqual(reg.status_code, 201, reg.text)

        # 2. POST /api/v1/auth/login (use admin for supervisor knowledge upload)
        login = self.client.post("/api/v1/auth/login", json={"email": "admin@novamart.com", "password": "Admin@Voxora!"})
        self.assertEqual(login.status_code, 200)
        hdrs = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # 3. POST /api/v1/conversations/start
        st = self.client.post("/api/v1/conversations/start", headers=hdrs, json={"channel": "web-voice"})
        self.assertEqual(st.status_code, 201, st.text)
        cid = st.json()["conversation_id"]

        # 4. POST /api/v1/conversations/message (auth gate -> Maya -> reply)
        m1 = self.client.post(
            "/api/v1/conversations/message",
            headers=hdrs,
            json={"conversation_id": cid, "text": "I ordered a laptop three days ago. Where is my order? And I want to change the delivery address."},
        )
        self.assertEqual(m1.status_code, 200, m1.text)
        self.assertEqual(len(m1.json()["orchestrator_trace"]), 6)
        self.assertFalse(m1.json()["customer_verified"])

        # 5. GET /api/v1/conversations/{id}
        g_conv = self.client.get(f"/api/v1/conversations/{cid}", headers=hdrs)
        self.assertEqual(g_conv.status_code, 200)
        self.assertGreaterEqual(len(g_conv.json()["turns"]), 2)

        # 6. POST /api/v1/conversations/{id}/end
        end_c = self.client.post(f"/api/v1/conversations/{cid}/end", headers=hdrs)
        self.assertEqual(end_c.status_code, 200)

        # 7. GET /api/v1/customers/{id}
        cust = self.client.get("/api/v1/customers/CUST-1001", headers=hdrs)
        self.assertEqual(cust.status_code, 200)
        self.assertNotIn("verification_pin_hash", cust.json()["customer"])

        # 8. GET /api/v1/orders/{order_id}
        ord_res = self.client.get("/api/v1/orders/ORD-88421", headers=hdrs)
        self.assertEqual(ord_res.status_code, 200)
        self.assertTrue(ord_res.json()["order"]["address_change_allowed"])

        # 9. PATCH /api/v1/orders/{order_id}/address (allowed for processing, blocked for shipped)
        upd_ok = self.client.patch(
            "/api/v1/orders/ORD-88421/address",
            headers=hdrs,
            json={"new_address": "101 Koramangala 4th Block, Bengaluru 560034"},
        )
        self.assertEqual(upd_ok.status_code, 200)
        self.assertTrue(upd_ok.json()["allowed"])
        self.assertTrue(upd_ok.json()["audit_hash"])

        upd_blk = self.client.patch(
            "/api/v1/orders/ORD-88109/address",
            headers=hdrs,
            json={"new_address": "101 Marine Drive, Mumbai 400002"},
        )
        self.assertEqual(upd_blk.status_code, 200)
        self.assertFalse(upd_blk.json()["allowed"])

        # 10. POST /api/v1/knowledge/upload
        up = self.client.post(
            "/api/v1/knowledge/upload",
            headers=hdrs,
            files={"file": ("express-shipping.txt", io.BytesIO(b"Express laptop shipping takes 2 business days nationwide."), "text/plain")},
            data={"category": "shipping", "tags": "express,laptop"},
        )
        self.assertEqual(up.status_code, 200, up.text)

        # 11. POST /api/v1/knowledge/query
        q = self.client.post("/api/v1/knowledge/query", headers=hdrs, json={"query": "express laptop shipping 2 business days", "top_k": 3})
        self.assertEqual(q.status_code, 200)
        self.assertEqual(q.json()["citations"][0]["doc_id"], "express-shipping")

        # 12. GET /api/v1/analytics/overview
        ov = self.client.get("/api/v1/analytics/overview", headers=hdrs)
        self.assertEqual(ov.status_code, 200)
        self.assertIn("usage", ov.json())

        # 13. GET /api/v1/analytics/conversations
        conv_a = self.client.get("/api/v1/analytics/conversations", headers=hdrs)
        self.assertEqual(conv_a.status_code, 200)
        self.assertIn("call_history", conv_a.json())

        # Audit hash chain remains valid across all operations
        ver = self.client.get("/api/v1/audit/verify", headers=hdrs).json()
        self.assertTrue(ver["valid"])


if __name__ == "__main__":
    unittest.main()

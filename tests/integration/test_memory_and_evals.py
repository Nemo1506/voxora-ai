"""Tests for access-controlled Adaptive Conversational Memory and live evaluations API."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fastapi.testclient import TestClient

from voxora.api.main import create_app
from voxora.config import Settings
from voxora.memory.adaptive_memory import AdaptiveMemoryStore
from voxora.storage.database import Database
from voxora.storage.seed import seed_database


class TestAdaptiveMemoryAndEvalsAPI(unittest.TestCase):
    def test_cross_session_memory_access_control(self) -> None:
        db = Database(":memory:")
        seed_database(db)
        mem = AdaptiveMemoryStore(db)
        mem.record(
            tenant_id="novamart",
            customer_id="CUST-1001",
            source_session_id="ses-old-1",
            memory_type="address_update",
            summary="Updated delivery address on ORD-88421 to Indiranagar, Bengaluru.",
        )

        # Unauthenticated caller MUST receive empty memory
        self.assertEqual(mem.recall(tenant_id="novamart", verified_customer_id=None), [])
        # Different customer MUST NOT see Maya's memory
        self.assertEqual(mem.recall(tenant_id="novamart", verified_customer_id="CUST-1002"), [])
        # Different tenant MUST NOT see Maya's memory
        self.assertEqual(mem.recall(tenant_id="veloxgear", verified_customer_id="CUST-1001"), [])
        # Verified Maya DOES recall her previous call memory
        maya_mem = mem.recall(tenant_id="novamart", verified_customer_id="CUST-1001")
        self.assertEqual(len(maya_mem), 1)
        self.assertIn("ORD-88421", maya_mem[0]["summary"])

    def test_latest_evaluations_endpoint(self) -> None:
        cfg = Settings(db_path=":memory:", stt_provider="mock", llm_provider="local", tts_provider="synth", embedded_worker=False)
        client = TestClient(create_app(cfg))
        tok = client.post("/api/v1/auth/login", json={"email": "admin@novamart.com", "password": "Admin@Voxora!"}).json()["access_token"]
        resp = client.get("/api/v1/evaluations/latest", headers={"Authorization": f"Bearer {tok}"})
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["available"])
        self.assertIn("wer", data["report"])
        self.assertIn("task_completion_rate", data["report"])
        self.assertIn("hallucination_rate", data["report"])


if __name__ == "__main__":
    unittest.main()

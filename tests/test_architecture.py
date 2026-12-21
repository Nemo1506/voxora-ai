"""Tests for all 10 phases: 6-agent LangGraph DAG, PDF/DOCX extraction, Kafka idempotency, services & cost tracking."""

from __future__ import annotations

import asyncio
import io
import sys
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from voxora.distributed.worker import AsyncWorker
from voxora.infra.kafka_bus import KAFKA_TOPIC_MAP, KafkaEventBusAdapter
from voxora.infra.livekit_adapter import create_livekit_access_token
from voxora.infra.qdrant_store import EmbeddedVectorStore, hashed_embedding
from voxora.infra.redis_cache import MemorySessionCache
from voxora.orchestrator.graph import VoxoraOrchestrator
from voxora.orchestrator.state import OrchestratorState
from voxora.rag.corpus import load_kb_corpus
from voxora.rag.document_loader import extract_text_from_upload
from voxora.rag.hybrid_retriever import HybridRetriever
from voxora.services.customer_service import CustomerService
from voxora.services.order_service import OrderService
from voxora.services.support_service import SupportService
from voxora.storage.database import Database
from voxora.storage.seed import seed_database


class TestTargetArchitecture(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Database(":memory:")
        seed_database(self.db)
        self.retriever = HybridRetriever()
        load_kb_corpus("data/kb", self.db, self.retriever)

    def test_six_agent_langgraph_dag_routes_and_traces(self) -> None:
        orch = VoxoraOrchestrator(EmbeddedVectorStore(self.retriever))
        state = OrchestratorState(
            session_id="ses-arch",
            tenant_id="novamart",
            trace_id="tr-arch",
            raw_user_text="I ordered a laptop three days ago. Where is my order? And I want to change the delivery address.",
        )
        out = asyncio.run(orch.run_turn_analysis(state))
        nodes = {n.node for n in out.node_traces}
        self.assertEqual(
            nodes,
            {
                "intent_agent",
                "security_policy_agent",
                "knowledge_agent",
                "order_management_agent",
                "customer_support_agent",
                "response_agent",
            },
        )
        self.assertTrue(out.requires_auth_prompt)
        self.assertEqual(out.response_mode, "request_verification")

    def test_docx_and_pdf_text_extraction(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>Refunds are allowed within 30 days of delivery.</w:t></w:r></w:p></w:body>'
                '</w:document>',
            )
        docx_text = extract_text_from_upload("refund-policy.docx", buf.getvalue())
        self.assertIn("30 days of delivery", docx_text)

        fake_pdf = b"%PDF-1.4\nBT (Shipping policy covers express laptop delivery.) Tj ET"
        pdf_text = extract_text_from_upload("shipping.pdf", fake_pdf)
        self.assertIn("express laptop delivery", pdf_text)

    def test_canonical_kafka_events_and_idempotent_worker(self) -> None:
        for ev in (
            "conversation.started",
            "transcription.completed",
            "intent.detected",
            "order.updated",
            "conversation.completed",
            "analytics.generated",
        ):
            self.assertIn(ev, KAFKA_TOPIC_MAP)

        bus = KafkaEventBusAdapter(self.db)
        worker = AsyncWorker(self.db, bus)
        eid = bus.publish("intent.detected", "novamart", "tr-idem", {"intent": "order_tracking"})
        asyncio.run(worker.process_once())
        row_before = self.db.fetch_one("SELECT metric_value FROM analytics_rollups WHERE tenant_id='novamart' AND metric_key='kafka_intent_detected'")
        self.assertEqual(row_before["metric_value"], 1.0)

        # Simulate Kafka redelivery of the exact same event_id -> must NOT double-count!
        self.db.execute("UPDATE domain_events SET status='pending', next_run_ts=0 WHERE event_id=?", (eid,))
        asyncio.run(worker.process_once())
        row_after = self.db.fetch_one("SELECT metric_value FROM analytics_rollups WHERE tenant_id='novamart' AND metric_key='kafka_intent_detected'")
        self.assertEqual(row_after["metric_value"], 1.0)

    def test_domain_services_and_infra_adapters(self) -> None:
        cust = CustomerService(self.db)
        orders = OrderService(self.db)
        support = SupportService(self.db)

        auth_res = cust.authenticate("novamart", "maya.sharma@gmail.com", "4821")
        self.assertTrue(auth_res["authorized"])
        cid = auth_res["customer_id"]
        elig = orders.check_address_change_eligibility("novamart", cid, "ORD-88421")
        self.assertTrue(elig["address_change_allowed"])

        tk = support.create_ticket(
            tenant_id="novamart", session_id="ses-s", title="Test Billing Ticket",
            description="Double charge", severity="P2", category="billing",
            caller_email="maya.sharma@gmail.com", kb_refs=["billing-invoices-payments"],
        )
        self.assertEqual(tk["assigned_queue"], "billing-care")

        tok = create_livekit_access_token(api_key="devkey", api_secret="secret", room="r1", identity="u1", name="Maya")
        self.assertEqual(len(tok.split(".")), 3)
        self.assertEqual(len(hashed_embedding("laptop order tracking", dims=128)), 128)
        cache = MemorySessionCache()
        cache.set("s1", {"verified_customer_id": "CUST-1001"}, ttl_s=60)
        self.assertEqual(cache.get("s1")["verified_customer_id"], "CUST-1001")


if __name__ == "__main__":
    unittest.main()

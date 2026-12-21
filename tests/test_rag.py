"""Unit tests for Voxora AI Hybrid BM25 + TF-IDF + RRF Policy RAG retriever."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from voxora.rag.chunker import KBDocument
from voxora.rag.corpus import load_kb_corpus
from voxora.rag.hybrid_retriever import HybridRetriever
from voxora.storage.database import Database


class TestHybridRAG(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Database(":memory:")
        self.retriever = HybridRetriever()
        self.count = load_kb_corpus("data/kb", self.db, self.retriever)

    def test_corpus_loads_policies(self) -> None:
        self.assertGreaterEqual(self.count, 8)

    def test_address_change_policy_retrieval(self) -> None:
        hits = self.retriever.search("change delivery address shipped order reroute", top_k=3)
        self.assertTrue(hits)
        self.assertEqual(hits[0].doc_id, "address-change-policy")

    def test_wismo_order_tracking_retrieval(self) -> None:
        hits = self.retriever.search("where is my laptop order tracking status", top_k=3)
        self.assertTrue(hits)
        self.assertIn("order-tracking-wismo", [h.doc_id for h in hits[:2]])

    def test_returns_policy_retrieval(self) -> None:
        hits = self.retriever.search("damaged monitor return refund warranty", top_k=3)
        self.assertTrue(hits)
        self.assertEqual(hits[0].doc_id, "returns-refunds-warranty")

    def test_tenant_scoped_live_upsert(self) -> None:
        self.retriever.upsert_document(
            KBDocument(
                doc_id="novamart-vip-holiday",
                title="NovaMart VIP Same-Day Drone Delivery",
                category="shipping",
                tags=["drone", "vip", "holiday"],
                source_path="tenant/novamart/novamart-vip-holiday.md",
                content="## Eligibility\nVIP members qualify for same-day drone delivery.",
                tenant_id="novamart",
            )
        )
        nm_hits = self.retriever.search("drone delivery vip", top_k=3, tenant_id="novamart")
        vg_hits = self.retriever.search("drone delivery vip", top_k=3, tenant_id="veloxgear")
        self.assertEqual(nm_hits[0].doc_id, "novamart-vip-holiday")
        self.assertNotIn("novamart-vip-holiday", [h.doc_id for h in vg_hits])


if __name__ == "__main__":
    unittest.main()

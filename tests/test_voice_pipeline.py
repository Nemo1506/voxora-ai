"""Tests for the complete 9-step Voxora AI e-commerce voice flow, auth gate & address policy."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from voxora.config import Settings
from voxora.distributed.event_bus import SqliteEventBus
from voxora.distributed.worker import AsyncWorker
from voxora.domain.models import AuthenticatedUser, Role
from voxora.rag.corpus import load_kb_corpus
from voxora.rag.hybrid_retriever import HybridRetriever
from voxora.security.audit import AuditLogger
from voxora.storage.database import Database
from voxora.storage.seed import seed_database
from voxora.tools.ecommerce_tools import build_ecommerce_tool_registry
from voxora.tools.registry import ToolContext
from voxora.voice.audio_utils import pack_demo_sine_pcm16
from voxora.voice.factory import ProviderSuite
from voxora.voice.pipeline import VoiceSessionOrchestrator
from voxora.voice.vad import AdaptiveVAD


class TestVoxoraVoicePipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.db = Database(":memory:")
        seed_database(self.db)
        self.audit = AuditLogger(self.db)
        self.retriever = HybridRetriever()
        load_kb_corpus("data/kb", self.db, self.retriever)
        self.bus = SqliteEventBus(self.db)
        self.tools = build_ecommerce_tool_registry(self.retriever, on_event=self.bus.publish)
        self.providers = ProviderSuite(Settings(stt_provider="mock", llm_provider="local", tts_provider="synth", db_path=":memory:"))
        self.agent = AuthenticatedUser("u1", "agent@novamart.com", "Agent", "novamart", "NovaMart Retail", Role.AGENT)

    def test_vad_detects_speech_start_and_end(self) -> None:
        vad = AdaptiveVAD(hangover_frames=3, min_speech_frames=2)
        vf = pack_demo_sine_pcm16(duration_s=0.04, freq=300.0)
        sf = bytes(len(vf))
        evts = [vad.process(vf).event for _ in range(3)] + [vad.process(sf).event for _ in range(4)]
        self.assertIn("speech_start", evts)
        self.assertIn("speech_end", evts)

    def test_unauthenticated_order_access_is_blocked(self) -> None:
        ctx = ToolContext(self.agent, "ses-auth-gate", "tr-1", self.db, self.audit, verified_customer_id=None)
        res = asyncio.run(self.tools.execute("get_customer_orders", {}, ctx))
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("requires_customer_auth"))

    def test_nine_step_maya_processing_laptop_flow(self) -> None:
        async def _run():
            emitted = []
            audio_chunks = []
            orch = VoiceSessionOrchestrator(
                session_id="ses-maya-flow",
                user=self.agent,
                db=self.db,
                audit=self.audit,
                retriever=self.retriever,
                tools=self.tools,
                providers=self.providers,
                event_bus=self.bus,
                emit_json=lambda p: _append(emitted, p),
                emit_bytes=lambda b: _append(audio_chunks, b),
            )
            # Turn 1: asks for laptop order + address change -> must request auth first
            await (await orch.start_text_turn("I ordered a laptop three days ago. Where is my order? And I want to change the delivery address."))
            self.assertIsNone(orch.session_state["verified_customer_id"])

            # Turn 2: authenticates Maya (processing laptop) -> fetches order + confirms change ALLOWED
            await (await orch.start_text_turn("My email is maya.sharma@gmail.com and my PIN is 4821."))
            self.assertEqual(orch.session_state["verified_customer_id"], "CUST-1001")

            # Turn 3: updates delivery address in SQLite
            await (await orch.start_text_turn("Change the delivery address to 99 Indiranagar 100 Feet Road, Bengaluru 560038."))
            row = self.db.fetch_one("SELECT shipping_address FROM orders WHERE order_id = 'ORD-88421'")
            self.assertIn("Indiranagar", row["shipping_address"])
            self.assertTrue(audio_chunks)

            # Worker generates post-call analytics report
            self.bus.publish("session.completed", "novamart", "tr-rpt", {"session_id": "ses-maya-flow"})
            worker = AsyncWorker(self.db, self.bus)
            await worker.process_once()
            await worker.process_once()
            rpt = self.db.fetch_one("SELECT * FROM analytics_reports WHERE session_id = 'ses-maya-flow'")
            self.assertIsNotNone(rpt)
            self.assertEqual(rpt["customer_authenticated"], 1)
            self.assertEqual(rpt["resolution_status"], "resolved_self_service")

        asyncio.run(_run())

    def test_rohan_shipped_laptop_escalates_instead_of_editing(self) -> None:
        async def _run():
            emitted = []
            orch = VoiceSessionOrchestrator(
                session_id="ses-rohan-flow",
                user=self.agent,
                db=self.db,
                audit=self.audit,
                retriever=self.retriever,
                tools=self.tools,
                providers=self.providers,
                event_bus=self.bus,
                emit_json=lambda p: _append(emitted, p),
                emit_bytes=lambda _: _noop(),
                speak_enabled=False,
            )
            await (await orch.start_text_turn("My email is rohan.kapoor@gmail.com and my PIN is 9104."))
            tools_called = [e["name"] for e in emitted if e.get("type") == "tool.result"]
            self.assertIn("authenticate_customer", tools_called)
            self.assertIn("check_address_change_eligibility", tools_called)
            self.assertIn("escalate_to_human_agent", tools_called)

        asyncio.run(_run())


async def _append(lst, item):
    lst.append(item)


async def _noop():
    return None


if __name__ == "__main__":
    unittest.main()

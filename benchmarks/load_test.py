"""Concurrent pipeline latency & throughput load benchmark for Voxora AI."""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from voxora.config import Settings
from voxora.distributed.event_bus import SqliteEventBus
from voxora.domain.models import AuthenticatedUser, Role
from voxora.rag.corpus import load_kb_corpus
from voxora.rag.hybrid_retriever import HybridRetriever
from voxora.security.audit import AuditLogger
from voxora.storage.database import Database
from voxora.storage.seed import seed_database
from voxora.tools.ecommerce_tools import build_ecommerce_tool_registry
from voxora.voice.factory import ProviderSuite
from voxora.voice.pipeline import VoiceSessionOrchestrator


async def run_benchmark(concurrency: int = 8, turns_per_session: int = 3) -> dict:
    db = Database(":memory:")
    seed_database(db)
    audit = AuditLogger(db)
    retriever = HybridRetriever()
    load_kb_corpus(str(ROOT / "data" / "kb"), db, retriever)
    bus = SqliteEventBus(db)
    tools = build_ecommerce_tool_registry(retriever, on_event=bus.publish)
    providers = ProviderSuite(Settings(stt_provider="mock", llm_provider="local", tts_provider="synth", db_path=":memory:"))
    user = AuthenticatedUser("bench", "agent@novamart.com", "Bench", "novamart", "NovaMart Retail", Role.AGENT)

    queries = [
        "I ordered a laptop three days ago. Where is my order? And I want to change the delivery address.",
        "My email is maya.sharma@gmail.com and my PIN is 4821.",
        "I want to return a damaged monitor and get a refund.",
    ]

    latencies: list[float] = []
    t_start = time.perf_counter()

    async def worker_session(idx: int) -> None:
        async def noop(_):
            return None

        orch = VoiceSessionOrchestrator(
            session_id=f"bench-{idx}", user=user, db=db, audit=audit,
            retriever=retriever, tools=tools, providers=providers,
            event_bus=bus, emit_json=noop, emit_bytes=noop, speak_enabled=True,
        )
        for t in range(turns_per_session):
            t0 = time.perf_counter()
            await (await orch.start_text_turn(queries[t % len(queries)]))
            latencies.append((time.perf_counter() - t0) * 1000.0)

    await asyncio.gather(*(worker_session(i) for i in range(concurrency)))
    wall_s = time.perf_counter() - t_start
    latencies.sort()

    def pct(p: float) -> float:
        i = max(0, min(len(latencies) - 1, math.ceil((p / 100.0) * len(latencies)) - 1))
        return round(latencies[i], 2)

    result = {
        "concurrency": concurrency,
        "total_turns": len(latencies),
        "wall_time_s": round(wall_s, 3),
        "throughput_turns_per_sec": round(len(latencies) / max(0.001, wall_s), 2),
        "p50_ms": pct(50),
        "p95_ms": pct(95),
        "p99_ms": pct(99),
        "audit_chain_valid": audit.verify_chain()["valid"],
    }
    (ROOT / "benchmarks" / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    asyncio.run(run_benchmark())

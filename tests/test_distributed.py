"""Tests for circuit breakers, rate limiting, durable event bus, retries, and DLQ replay."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from voxora.distributed.circuit_breaker import BreakerState, CircuitBreaker
from voxora.distributed.event_bus import SqliteEventBus
from voxora.distributed.rate_limiter import TenantRateLimiter
from voxora.distributed.worker import AsyncWorker
from voxora.domain.exceptions import CircuitOpenError, RateLimitError
from voxora.storage.database import Database
from voxora.storage.seed import seed_database


class TestDistributedPrimitives(unittest.TestCase):
    def test_circuit_breaker_lifecycle(self) -> None:
        cb = CircuitBreaker("llm", failure_threshold=2, recovery_timeout_s=0.05)
        self.assertEqual(cb.state, BreakerState.CLOSED)
        cb.record_failure("timeout 1")
        self.assertEqual(cb.state, BreakerState.CLOSED)
        cb.record_failure("timeout 2")
        self.assertEqual(cb.state, BreakerState.OPEN)
        with self.assertRaises(CircuitOpenError):
            cb.before_call()
        import time

        time.sleep(0.08)
        self.assertEqual(cb.state, BreakerState.HALF_OPEN)
        cb.record_success()
        self.assertEqual(cb.state, BreakerState.CLOSED)

    def test_rate_limiter_enforces_budget(self) -> None:
        rl = TenantRateLimiter(requests_per_minute=10)
        for _ in range(10):
            rl.check("novamart")
        with self.assertRaises(RateLimitError):
            rl.check("novamart")
        # Different tenant remains unaffected
        rl.check("veloxgear")

    def test_event_bus_dlq_and_replay(self) -> None:
        db = Database(":memory:")
        seed_database(db)
        bus = SqliteEventBus(db, max_attempts=2)
        worker = AsyncWorker(db, bus)

        eid = bus.publish("poison.test", "novamart", "trace-1", {"demo": True})
        asyncio.run(worker.process_once())
        row1 = db.fetch_one("SELECT status, attempts FROM domain_events WHERE event_id = ?", (eid,))
        self.assertEqual(row1["status"], "pending")
        self.assertEqual(row1["attempts"], 1)

        # Force immediate retry eligibility and exhaust max attempts -> dead_letter
        db.execute("UPDATE domain_events SET next_run_ts = 0 WHERE event_id = ?", (eid,))
        asyncio.run(worker.process_once())
        row2 = db.fetch_one("SELECT status, attempts FROM domain_events WHERE event_id = ?", (eid,))
        self.assertEqual(row2["status"], "dead_letter")
        self.assertEqual(row2["attempts"], 2)

        replayed = bus.replay_dlq()
        self.assertEqual(replayed, 1)
        row3 = db.fetch_one("SELECT status, attempts FROM domain_events WHERE event_id = ?", (eid,))
        self.assertEqual(row3["status"], "pending")
        self.assertEqual(row3["attempts"], 0)


if __name__ == "__main__":
    unittest.main()

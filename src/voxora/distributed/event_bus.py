"""Durable EventBus abstraction: SQLite-WAL (default) and Redis Streams adapter."""

from __future__ import annotations

import json
import random
import time
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from voxora.domain.models import utc_now_iso
from voxora.observability.metrics import metrics
from voxora.storage.database import Database, json_dumps


@dataclass(slots=True)
class DomainEvent:
    event_id: str
    event_type: str
    tenant_id: str
    trace_id: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    status: str


class EventBus(ABC):
    @abstractmethod
    def publish(self, event_type: str, tenant_id: str, trace_id: str, payload: dict[str, Any]) -> str:
        ...

    @abstractmethod
    def claim_batch(self, worker_id: str, limit: int = 10) -> list[DomainEvent]:
        ...

    @abstractmethod
    def ack(self, event_id: str) -> None:
        ...

    @abstractmethod
    def fail(self, event_id: str, error: str) -> str:
        ...

    @abstractmethod
    def replay_dlq(self) -> int:
        ...

    @abstractmethod
    def stats(self) -> dict[str, Any]:
        ...


class SqliteEventBus(EventBus):
    """Durable multi-process event bus backed by SQLite WAL with retry/backoff & DLQ."""

    def __init__(self, db: Database, *, max_attempts: int = 3) -> None:
        self.db = db
        self.max_attempts = max_attempts

    def publish(self, event_type: str, tenant_id: str, trace_id: str, payload: dict[str, Any]) -> str:
        event_id = f"evt-{uuid.uuid4().hex[:12]}"
        now_iso = utc_now_iso()
        now_ts = time.time()
        self.db.execute(
            """
            INSERT INTO domain_events (
                event_id, event_type, tenant_id, trace_id, payload_json,
                status, attempts, max_attempts, next_run_ts, locked_by,
                last_error, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, 'pending', 0, ?, ?, NULL, NULL, ?, ?)
            """,
            (event_id, event_type, tenant_id, trace_id, json_dumps(payload), self.max_attempts, now_ts, now_iso, now_iso),
        )
        metrics.inc("voxora_events_published_total", labels={"type": event_type})
        return event_id

    def claim_batch(self, worker_id: str, limit: int = 10) -> list[DomainEvent]:
        now_ts = time.time()
        now_iso = utc_now_iso()
        claimed: list[DomainEvent] = []
        with self.db.connection() as conn:
            rows = conn.execute(
                """
                SELECT event_id, event_type, tenant_id, trace_id, payload_json, attempts, max_attempts, status
                FROM domain_events
                WHERE status = 'pending' AND next_run_ts <= ?
                ORDER BY created_at ASC
                LIMIT ?
                """,
                (now_ts, limit),
            ).fetchall()
            for r in rows:
                cur = conn.execute(
                    """
                    UPDATE domain_events
                    SET status = 'processing', attempts = attempts + 1, locked_by = ?, updated_at = ?
                    WHERE event_id = ? AND status = 'pending'
                    """,
                    (worker_id, now_iso, r["event_id"]),
                )
                if cur.rowcount == 1:
                    claimed.append(
                        DomainEvent(
                            event_id=r["event_id"],
                            event_type=r["event_type"],
                            tenant_id=r["tenant_id"],
                            trace_id=r["trace_id"],
                            payload=json.loads(r["payload_json"]),
                            attempts=r["attempts"] + 1,
                            max_attempts=r["max_attempts"],
                            status="processing",
                        )
                    )
        return claimed

    def ack(self, event_id: str) -> None:
        self.db.execute(
            "UPDATE domain_events SET status = 'completed', locked_by = NULL, updated_at = ? WHERE event_id = ?",
            (utc_now_iso(), event_id),
        )
        metrics.inc("voxora_events_processed_total", labels={"outcome": "completed"})

    def fail(self, event_id: str, error: str) -> str:
        row = self.db.fetch_one("SELECT attempts, max_attempts FROM domain_events WHERE event_id = ?", (event_id,))
        if not row:
            return "missing"
        now_iso = utc_now_iso()
        if row["attempts"] >= row["max_attempts"]:
            self.db.execute(
                "UPDATE domain_events SET status = 'dead_letter', locked_by = NULL, last_error = ?, updated_at = ? WHERE event_id = ?",
                (error[:300], now_iso, event_id),
            )
            metrics.inc("voxora_events_dlq_total")
            return "dead_letter"
        backoff_s = (0.5 * (2 ** row["attempts"])) + random.uniform(0.05, 0.25)
        self.db.execute(
            "UPDATE domain_events SET status = 'pending', locked_by = NULL, next_run_ts = ?, last_error = ?, updated_at = ? WHERE event_id = ?",
            (time.time() + backoff_s, error[:300], now_iso, event_id),
        )
        metrics.inc("voxora_events_processed_total", labels={"outcome": "retried"})
        return "pending"

    def replay_dlq(self) -> int:
        now_iso = utc_now_iso()
        return self.db.execute(
            "UPDATE domain_events SET status = 'pending', attempts = 0, next_run_ts = ?, last_error = NULL, updated_at = ? WHERE status = 'dead_letter'",
            (time.time(), now_iso),
        )

    def recent_events(self, limit: int = 30) -> list[dict[str, Any]]:
        return self.db.fetch_all(
            """
            SELECT event_id, event_type, tenant_id, trace_id, status, attempts, max_attempts, last_error, created_at, updated_at
            FROM domain_events
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,),
        )

    def stats(self) -> dict[str, Any]:
        rows = self.db.fetch_all("SELECT status, COUNT(*) AS cnt FROM domain_events GROUP BY status")
        counts = {"pending": 0, "processing": 0, "completed": 0, "dead_letter": 0}
        for r in rows:
            counts[r["status"]] = r["cnt"]
        metrics.set_gauge("voxora_worker_queue_depth", float(counts["pending"]))
        return {
            "backend": "sqlite-wal",
            "counts": counts,
            "recent": self.recent_events(25),
        }


class RedisStreamsEventBus(EventBus):
    """Production Redis Streams adapter (requires redis package + running Redis)."""

    def __init__(self, redis_url: str, stream: str = "voxora:events", group: str = "aegis-workers") -> None:
        self.redis_url = redis_url
        self.stream = stream
        self.group = group
        self.dlq_stream = f"{stream}:dlq"
        import redis  # type: ignore[import-not-found]

        self._client = redis.Redis.from_url(redis_url, decode_responses=True)
        try:
            self._client.xgroup_create(self.stream, self.group, id="0", mkstream=True)
        except Exception:
            pass

    def publish(self, event_type: str, tenant_id: str, trace_id: str, payload: dict[str, Any]) -> str:
        eid = f"evt-{uuid.uuid4().hex[:12]}"
        self._client.xadd(
            self.stream,
            {
                "event_id": eid,
                "event_type": event_type,
                "tenant_id": tenant_id,
                "trace_id": trace_id,
                "payload_json": json_dumps(payload),
                "attempts": "0",
            },
        )
        metrics.inc("voxora_events_published_total", labels={"type": event_type})
        return eid

    def claim_batch(self, worker_id: str, limit: int = 10) -> list[DomainEvent]:
        res = self._client.xreadgroup(self.group, worker_id, {self.stream: ">"}, count=limit, block=100)
        events: list[DomainEvent] = []
        for _, entries in res:
            for msg_id, fields in entries:
                events.append(
                    DomainEvent(
                        event_id=msg_id,
                        event_type=fields["event_type"],
                        tenant_id=fields["tenant_id"],
                        trace_id=fields["trace_id"],
                        payload=json.loads(fields["payload_json"]),
                        attempts=int(fields.get("attempts", "0")) + 1,
                        max_attempts=3,
                        status="processing",
                    )
                )
        return events

    def ack(self, event_id: str) -> None:
        self._client.xack(self.stream, self.group, event_id)
        metrics.inc("voxora_events_processed_total", labels={"outcome": "completed"})

    def fail(self, event_id: str, error: str) -> str:
        self._client.xadd(self.dlq_stream, {"event_id": event_id, "error": error[:300]})
        self._client.xack(self.stream, self.group, event_id)
        metrics.inc("voxora_events_dlq_total")
        return "dead_letter"

    def replay_dlq(self) -> int:
        return 0

    def stats(self) -> dict[str, Any]:
        info = self._client.xinfo_stream(self.stream)
        return {"backend": "redis-streams", "counts": {"pending": info.get("length", 0), "processing": 0, "completed": 0, "dead_letter": self._client.xlen(self.dlq_stream)}, "recent": []}


def create_event_bus(backend: str, db: Database, *, redis_url: str = "", max_attempts: int = 3) -> EventBus:
    if backend == "redis" and redis_url:
        try:
            return RedisStreamsEventBus(redis_url)
        except Exception:
            # Graceful fallback to durable SQLite WAL event bus
            pass
    return SqliteEventBus(db, max_attempts=max_attempts)

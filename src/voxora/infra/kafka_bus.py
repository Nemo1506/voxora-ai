"""Apache Kafka topic-routing EventBus adapter (with durable local SQLite-WAL fallback)."""

from __future__ import annotations

from typing import Any

from voxora.distributed.event_bus import EventBus, SqliteEventBus
from voxora.storage.database import Database

KAFKA_TOPIC_MAP = {
    "conversation.started": "voxora.calls.events",
    "transcription.completed": "voxora.calls.events",
    "intent.detected": "voxora.calls.events",
    "turn.completed": "voxora.calls.events",
    "conversation.completed": "voxora.calls.events",
    "session.completed": "voxora.calls.events",
    "analytics.generated": "voxora.analytics.events",
    "order.updated": "voxora.orders.events",
    "ticket.created": "voxora.notifications.events",
    "escalation.requested": "voxora.notifications.events",
    "guardrail.alert": "voxora.security.events",
}


class KafkaEventBusAdapter(SqliteEventBus):
    """Maps domain events onto Apache Kafka topics; uses aiokafka/kafka-python when brokers are set."""

    def __init__(self, db: Database, *, bootstrap_servers: str = "", max_attempts: int = 3) -> None:
        super().__init__(db, max_attempts=max_attempts)
        self.bootstrap_servers = bootstrap_servers.strip()
        self.backend_label = "kafka" if self.bootstrap_servers else "kafka-compat-sqlite-wal"
        self._topic_counts: dict[str, int] = {t: 0 for t in set(KAFKA_TOPIC_MAP.values())}
        self._producer = None
        if self.bootstrap_servers:
            try:
                from kafka import KafkaProducer  # type: ignore[import-not-found]
                import json

                self._producer = KafkaProducer(
                    bootstrap_servers=self.bootstrap_servers.split(","),
                    value_serializer=lambda v: json.dumps(v).encode("utf-8"),
                )
            except Exception:
                self.backend_label = "kafka-compat-sqlite-wal"
                self._producer = None

    def publish(self, event_type: str, tenant_id: str, trace_id: str, payload: dict[str, Any]) -> str:
        topic = KAFKA_TOPIC_MAP.get(event_type, "voxora.calls.events")
        self._topic_counts[topic] = self._topic_counts.get(topic, 0) + 1
        enriched = {**payload, "_kafka_topic": topic}
        if self._producer is not None:
            try:
                self._producer.send(topic, {"event_type": event_type, "tenant_id": tenant_id, "trace_id": trace_id, "payload": enriched})
            except Exception:
                pass
        return super().publish(event_type, tenant_id, trace_id, enriched)

    def stats(self) -> dict[str, Any]:
        base = super().stats()
        base["backend"] = self.backend_label
        base["topics"] = dict(self._topic_counts)
        return base


def create_kafka_compat_bus(db: Database, *, bootstrap_servers: str = "", max_attempts: int = 3) -> EventBus:
    return KafkaEventBusAdapter(db, bootstrap_servers=bootstrap_servers, max_attempts=max_attempts)

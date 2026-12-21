"""The three specialized Kafka consumer workers: AnalyticsWorker, NotificationWorker, LoggingWorker."""

from __future__ import annotations

import threading
from collections import deque
from typing import Any

from voxora.distributed.event_bus import DomainEvent
from voxora.domain.models import utc_now_iso
from voxora.observability.logging import get_logger

logger = get_logger("voxora.workers")


class NotificationWorker:
    """Dispatches simulated/webhook customer SMS, email & agent escalation notifications."""

    name = "notification-worker"

    def __init__(self, maxlen: int = 40) -> None:
        self._lock = threading.Lock()
        self.sent_count = 0
        self._outbox: deque[dict[str, Any]] = deque(maxlen=maxlen)

    def handle(self, evt: DomainEvent) -> None:
        if evt.event_type == "order.updated":
            msg = f"Email/SMS sent: Delivery address updated for order {evt.payload.get('order_id')}."
        elif evt.event_type == "escalation.requested":
            msg = f"Slack/PagerDuty alert sent to {evt.payload.get('queue')} for ticket {evt.payload.get('ticket_id')}."
        elif evt.event_type == "ticket.created":
            msg = f"Support confirmation sent for ticket {evt.payload.get('ticket_id')} ({evt.payload.get('severity')})."
        else:
            return
        with self._lock:
            self.sent_count += 1
            self._outbox.appendleft({"ts": utc_now_iso(), "event_type": evt.event_type, "topic": evt.payload.get("_kafka_topic", "voxora.notifications.events"), "message": msg})

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {"name": self.name, "status": "running", "sent_count": self.sent_count, "recent": list(self._outbox)[:10]}


class LoggingWorker:
    """Aggregates structured compliance & security event logs from Kafka topics."""

    name = "logging-worker"

    def __init__(self, maxlen: int = 50) -> None:
        self._lock = threading.Lock()
        self.indexed_count = 0
        self._logs: deque[dict[str, Any]] = deque(maxlen=maxlen)

    def handle(self, evt: DomainEvent) -> None:
        entry = {
            "ts": utc_now_iso(),
            "event_id": evt.event_id,
            "event_type": evt.event_type,
            "topic": evt.payload.get("_kafka_topic", "voxora.calls.events"),
            "tenant_id": evt.tenant_id,
            "trace_id": evt.trace_id,
        }
        with self._lock:
            self.indexed_count += 1
            self._logs.appendleft(entry)
        logger.info("LoggingWorker indexed event", extra={"fields": entry})

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {"name": self.name, "status": "running", "indexed_count": self.indexed_count, "recent": list(self._logs)[:10]}

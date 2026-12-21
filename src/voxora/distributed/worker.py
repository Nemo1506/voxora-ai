"""Async background worker generating conversation analytics reports, QA scores, SLA drafts & webhooks."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import uuid

import httpx

from voxora.distributed.event_bus import DomainEvent, EventBus
from voxora.domain.models import utc_now_iso
from voxora.observability.logging import get_logger
from voxora.observability.tracing import traced_span
from voxora.storage.database import Database, json_dumps
from voxora.workers.specialized import LoggingWorker, NotificationWorker

logger = get_logger("voxora.worker")


def compute_webhook_signature(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


class AsyncWorker:
    """Runs either embedded inside the API process or standalone (`python run.py --mode worker`)."""

    def __init__(
        self,
        db: Database,
        bus: EventBus,
        *,
        poll_interval_s: float = 0.35,
        webhook_url: str = "",
        webhook_secret: str = "whsec_voxora_demo",
        worker_id: str | None = None,
    ) -> None:
        self.db = db
        self.bus = bus
        self.poll_interval_s = poll_interval_s
        self.webhook_url = webhook_url
        self.webhook_secret = webhook_secret
        self.worker_id = worker_id or f"worker-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self._stop = asyncio.Event()
        self.processed_count = 0
        self.notification_worker = NotificationWorker()
        self.logging_worker = LoggingWorker()

    def stop(self) -> None:
        self._stop.set()

    async def process_once(self) -> int:
        events = self.bus.claim_batch(self.worker_id, limit=10)
        for evt in events:
            try:
                await self._handle_event(evt)
                self.bus.ack(evt.event_id)
                self.processed_count += 1
            except Exception as exc:
                new_status = self.bus.fail(evt.event_id, f"{type(exc).__name__}: {exc}")
                logger.warning(
                    "Worker event failed",
                    extra={"fields": {"event_id": evt.event_id, "event_type": evt.event_type, "new_status": new_status, "error": str(exc)}},
                )
        return len(events)

    async def run_forever(self) -> None:
        logger.info("Background worker started", extra={"fields": {"worker_id": self.worker_id}})
        while not self._stop.is_set():
            count = await self.process_once()
            if count == 0:
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=self.poll_interval_s)
                except asyncio.TimeoutError:
                    continue
        logger.info("Background worker stopped", extra={"fields": {"worker_id": self.worker_id}})

    async def _handle_event(self, evt: DomainEvent) -> None:
        # Idempotent event handling guard (prevents duplicate side effects on Kafka redelivery)
        already = self.db.fetch_one("SELECT event_id FROM processed_events WHERE event_id = ?", (evt.event_id,))
        if already:
            return
        with traced_span(f"worker.{evt.event_type}", trace_id=evt.trace_id, attributes={"event_id": evt.event_id, "worker_id": self.worker_id}):
            if evt.event_type == "poison.test":
                raise RuntimeError("Simulated poison event failure for DLQ verification")
            # Fan-out to Logging & Notification Kafka consumer workers
            self.logging_worker.handle(evt)
            self.notification_worker.handle(evt)
            if evt.event_type in ("turn.completed", "transcription.completed"):
                self._handle_turn_completed(evt)
            elif evt.event_type in ("session.completed", "conversation.completed"):
                self._handle_session_completed(evt)
                self.bus.publish("analytics.generated", evt.tenant_id, evt.trace_id, {"session_id": evt.payload.get("session_id")})
            elif evt.event_type in ("conversation.started", "intent.detected"):
                self._bump_rollup(evt.tenant_id, f"kafka_{evt.event_type.replace('.', '_')}", 1.0)
            elif evt.event_type == "analytics.generated":
                self._bump_rollup(evt.tenant_id, "analytics_reports_generated", 1.0)
            elif evt.event_type == "ticket.created":
                self._handle_ticket_created(evt)
                await self._dispatch_webhook(evt)
            elif evt.event_type == "escalation.requested":
                self._bump_rollup(evt.tenant_id, "escalations_created", 1.0)
                await self._dispatch_webhook(evt)
            elif evt.event_type == "order.updated":
                self._bump_rollup(evt.tenant_id, "orders_self_updated", 1.0)
            else:
                self._bump_rollup(evt.tenant_id, "events_other", 1.0)
            self.db.execute(
                "INSERT OR IGNORE INTO processed_events (event_id, consumer_group, event_type, processed_at) VALUES (?, ?, ?, ?)",
                (evt.event_id, "voxora-workers", evt.event_type, utc_now_iso()),
            )

    def _bump_rollup(self, tenant_id: str, key: str, delta: float) -> None:
        now = utc_now_iso()
        with self.db.connection() as conn:
            row = conn.execute(
                "SELECT metric_value FROM analytics_rollups WHERE tenant_id = ? AND metric_key = ?",
                (tenant_id, key),
            ).fetchone()
            new_val = (row["metric_value"] if row else 0.0) + delta
            conn.execute(
                "INSERT OR REPLACE INTO analytics_rollups (tenant_id, metric_key, metric_value, updated_at) VALUES (?, ?, ?, ?)",
                (tenant_id, key, new_val, now),
            )

    def _handle_turn_completed(self, evt: DomainEvent) -> None:
        self._bump_rollup(evt.tenant_id, "turns_completed", 1.0)
        session_id = evt.payload.get("session_id")
        if session_id:
            self._generate_analytics_report(evt.tenant_id, session_id, finalize=False)

    def _handle_session_completed(self, evt: DomainEvent) -> None:
        self._bump_rollup(evt.tenant_id, "sessions_completed", 1.0)
        session_id = evt.payload.get("session_id")
        if session_id:
            self._generate_analytics_report(evt.tenant_id, session_id, finalize=True)

    def _generate_analytics_report(self, tenant_id: str, session_id: str, *, finalize: bool) -> None:
        ses = self.db.fetch_one(
            "SELECT verified_customer_id, primary_intent FROM voice_sessions WHERE session_id = ?",
            (session_id,),
        )
        if not ses:
            return
        turns = self.db.fetch_all(
            "SELECT role, intent, content_redacted, citations_json, tool_calls_json, guardrail_flags_json, waterfall_json FROM session_turns WHERE session_id = ? ORDER BY created_at ASC",
            (session_id,),
        )
        qa_score, sentiment, risk, csat, actions, escalated, avg_e2e = _analyze_conversation(turns)
        authenticated = bool(ses.get("verified_customer_id"))
        primary_intent = ses.get("primary_intent") or "general_support"
        containment = not escalated
        resolution_status = "escalated_to_human" if escalated else ("resolved_self_service" if any(a in actions for a in ("update_delivery_address", "initiate_return_refund", "cancel_order")) else "assisted_in_progress")

        user_msgs = [t["content_redacted"] for t in turns if t["role"] == "user"]
        summary = (
            f"Intent: {primary_intent.replace('_', ' ')}. "
            f"Customer {'verified' if authenticated else 'not verified'}. "
            f"Executed {len(actions)} tool action(s) ({', '.join(actions) if actions else 'none'}). "
            f"Outcome: {resolution_status.replace('_', ' ')}. "
            f"QA: {qa_score:.1f}/100 | Predicted CSAT: {csat:.1f}/5.0 | Avg E2E: {avg_e2e:.0f} ms."
        )
        self.db.execute(
            "UPDATE voice_sessions SET qa_score = ?, sentiment = ?, escalation_risk = ?, summary = ? WHERE session_id = ?",
            (qa_score, sentiment, risk, summary, session_id),
        )
        report_id = f"rpt-{session_id.replace('ses-', '')}"
        now = utc_now_iso()
        self.db.execute(
            """
            INSERT OR REPLACE INTO analytics_reports (
                report_id, session_id, tenant_id, primary_intent, customer_authenticated,
                resolution_status, containment, qa_score, csat_prediction, sentiment,
                escalation_risk, turn_count, avg_e2e_ms, actions_taken_json, summary, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report_id,
                session_id,
                tenant_id,
                primary_intent,
                1 if authenticated else 0,
                resolution_status,
                1 if containment else 0,
                qa_score,
                csat,
                sentiment,
                risk,
                len(user_msgs),
                avg_e2e,
                json_dumps(actions),
                summary,
                now,
            ),
        )

    def _handle_ticket_created(self, evt: DomainEvent) -> None:
        self._bump_rollup(evt.tenant_id, "tickets_created", 1.0)
        ticket_id = evt.payload.get("ticket_id")
        if not ticket_id:
            return
        row = self.db.fetch_one("SELECT title, severity, category FROM tickets WHERE ticket_id = ?", (ticket_id,))
        if not row:
            return
        sla_min = {"P1": 15, "P2": 60, "P3": 240, "P4": 480}.get(row["severity"], 240)
        rca = (
            f"[Auto-Drafted by Voxora AI Worker] Severity {row['severity']} ({row['category']}) — SLA target: {sla_min} min.\n"
            f"Summary: {row['title']}.\n"
            f"Next steps: Review warm-transfer packet, linked policy citations, and customer order state before responding."
        )
        self.db.execute("UPDATE tickets SET rca_draft = ?, updated_at = ? WHERE ticket_id = ?", (rca, utc_now_iso(), ticket_id))

    async def _dispatch_webhook(self, evt: DomainEvent) -> None:
        if not self.webhook_url:
            return
        body = json_dumps(
            {"event_id": evt.event_id, "event_type": evt.event_type, "tenant_id": evt.tenant_id, "trace_id": evt.trace_id, "payload": evt.payload}
        ).encode("utf-8")
        sig = compute_webhook_signature(self.webhook_secret, body)
        status_label = "failed"
        code: int | None = None
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(self.webhook_url, content=body, headers={"Content-Type": "application/json", "X-Voxora-Signature": sig})
                code = resp.status_code
                status_label = "delivered" if resp.status_code < 400 else "failed"
        finally:
            self.db.execute(
                "INSERT INTO webhook_deliveries (delivery_id, tenant_id, event_id, target_url, signature, status, response_code, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (f"wh-{uuid.uuid4().hex[:10]}", evt.tenant_id, evt.event_id, self.webhook_url, sig, status_label, code, utc_now_iso()),
            )
        if status_label != "delivered":
            raise RuntimeError(f"Webhook delivery returned HTTP {code}")


def _analyze_conversation(turns: list[dict]) -> tuple[float, str, str, float, list[str], bool, float]:
    if not turns:
        return 100.0, "neutral", "low", 4.5, [], False, 0.0
    score = 88.0
    user_text = " ".join(t["content_redacted"].lower() for t in turns if t["role"] == "user")
    cited = False
    flagged = False
    escalated = False
    actions: list[str] = []
    e2e_samples: list[float] = []

    for t in turns:
        try:
            if json.loads(t.get("citations_json") or "[]"):
                cited = True
        except json.JSONDecodeError:
            pass
        try:
            if json.loads(t.get("guardrail_flags_json") or "[]"):
                flagged = True
        except json.JSONDecodeError:
            pass
        try:
            for tc in json.loads(t.get("tool_calls_json") or "[]"):
                nm = tc.get("name")
                if nm and nm not in actions:
                    actions.append(nm)
                if nm == "escalate_to_human_agent":
                    escalated = True
        except json.JSONDecodeError:
            pass
        try:
            wf = json.loads(t.get("waterfall_json") or "{}")
            if wf.get("e2e_ms"):
                e2e_samples.append(float(wf["e2e_ms"]))
        except (json.JSONDecodeError, ValueError):
            pass

    if cited:
        score += 5.0
    if "authenticate_customer" in actions:
        score += 4.0
    if "update_delivery_address" in actions:
        score += 3.0
    if flagged:
        score -= 10.0

    neg_hits = sum(1 for w in ("late", "damaged", "broken", "angry", "charged twice", "blocked", "wrong", "missing") if w in user_text)
    pos_hits = sum(1 for w in ("thanks", "thank you", "great", "perfect", "awesome", "done", "helpful") if w in user_text)

    if pos_hits > neg_hits or "update_delivery_address" in actions:
        sentiment = "positive"
        csat = 4.7
    elif neg_hits >= 2:
        sentiment = "frustrated"
        csat = 3.2
    elif neg_hits == 1 or escalated:
        sentiment = "neutral_concerned"
        csat = 3.8
    else:
        sentiment = "neutral"
        csat = 4.2

    risk = "high" if flagged or "fraud" in user_text else ("medium" if escalated or neg_hits >= 1 else "low")
    avg_e2e = round(sum(e2e_samples) / len(e2e_samples), 1) if e2e_samples else 0.0
    return round(max(45.0, min(100.0, score)), 1), sentiment, risk, csat, actions, escalated, avg_e2e

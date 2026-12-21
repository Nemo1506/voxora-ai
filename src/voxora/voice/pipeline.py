"""VoiceSessionOrchestrator: full-duplex Voxora AI pipeline with auth gate, intent tracking & waterfall."""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from typing import Any, Awaitable, Callable

from voxora.distributed.event_bus import EventBus
from voxora.domain.models import AuthenticatedUser, TurnWaterfall, utc_now_iso
from voxora.infra.qdrant_store import EmbeddedVectorStore
from voxora.infra.redis_cache import MemorySessionCache, SessionCache
from voxora.memory.adaptive_memory import AdaptiveMemoryStore
from voxora.observability.logging import get_logger, session_id_var, tenant_id_var, trace_id_var
from voxora.observability.metrics import metrics
from voxora.observability.tracing import new_trace_id, traced_span
from voxora.orchestrator.graph import VoxoraOrchestrator
from voxora.orchestrator.state import OrchestratorState
from voxora.rag.hybrid_retriever import HybridRetriever
from voxora.security.audit import AuditLogger
from voxora.security.guardrails import evaluate_input
from voxora.security.pii import redact_pii
from voxora.storage.database import Database, json_dumps
from voxora.tools.registry import ToolContext, ToolRegistry
from voxora.voice.factory import ProviderSuite
from voxora.voice.providers.llm_local_agent import classify_intent
from voxora.voice.vad import AdaptiveVAD

logger = get_logger("voxora.pipeline")

EmitJSON = Callable[[dict[str, Any]], Awaitable[None]]
EmitBytes = Callable[[bytes], Awaitable[None]]

_CLAUSE_SPLIT_RE = re.compile(r"([.!?;:])\s+")


class VoiceSessionOrchestrator:
    """Manages one live Voxora AI call with monotonic epoch barge-in & customer auth state."""

    def __init__(
        self,
        *,
        session_id: str,
        user: AuthenticatedUser,
        db: Database,
        audit: AuditLogger,
        retriever: HybridRetriever,
        tools: ToolRegistry,
        providers: ProviderSuite,
        event_bus: EventBus,
        emit_json: EmitJSON,
        emit_bytes: EmitBytes,
        redact_pii_enabled: bool = True,
        speak_enabled: bool = True,
        orchestrator: VoxoraOrchestrator | None = None,
        session_cache: SessionCache | None = None,
    ) -> None:
        self.session_id = session_id
        self.user = user
        self.db = db
        self.audit = audit
        self.retriever = retriever
        self.tools = tools
        self.providers = providers
        self.event_bus = event_bus
        self.emit_json = emit_json
        self.emit_bytes = emit_bytes
        self.redact_pii_enabled = redact_pii_enabled
        self.speak_enabled = speak_enabled
        self.orchestrator = orchestrator or VoxoraOrchestrator(EmbeddedVectorStore(retriever), redact_pii_enabled=redact_pii_enabled)
        self.session_cache = session_cache or MemorySessionCache()
        self.memory = AdaptiveMemoryStore(db)

        self.vad = AdaptiveVAD()
        self.history: list[dict[str, str]] = []
        cached = self.session_cache.get(self.session_id)
        self.session_state: dict[str, Any] = cached or {
            "verified_customer_id": None,
            "verified_customer_name": None,
            "last_order": None,
            "pending_intent": None,
        }
        self._epoch = 0
        self._active_task: asyncio.Task[None] | None = None
        self._cancel_event = asyncio.Event()
        self.ensure_session_row()

    def ensure_session_row(self) -> None:
        existing = self.db.fetch_one(
            "SELECT session_id, verified_customer_id FROM voice_sessions WHERE session_id = ?",
            (self.session_id,),
        )
        if existing:
            self.session_state["verified_customer_id"] = existing.get("verified_customer_id")
            return
        self.db.execute(
            """
            INSERT INTO voice_sessions (
                session_id, tenant_id, caller_email, created_by, status, channel,
                turn_count, barge_in_count, started_at, metadata_json
            ) VALUES (?, ?, ?, ?, 'active', 'web-voice', 0, 0, ?, '{}')
            """,
            (self.session_id, self.user.tenant_id, self.user.email, self.user.email, utc_now_iso()),
        )

    @property
    def current_epoch(self) -> int:
        return self._epoch

    async def interrupt(self, reason: str = "barge_in") -> int:
        dropped = self._epoch
        self._epoch += 1
        self._cancel_event.set()
        if self._active_task and not self._active_task.done():
            self._active_task.cancel()
            await asyncio.sleep(0)
        self._cancel_event = asyncio.Event()
        self.db.execute(
            "UPDATE voice_sessions SET barge_in_count = barge_in_count + 1 WHERE session_id = ?",
            (self.session_id,),
        )
        metrics.inc("voxora_barge_in_total", labels={"reason": reason})
        await self.emit_json(
            {"type": "control.interrupt", "reason": reason, "dropped_epoch": dropped, "new_epoch": self._epoch}
        )
        return self._epoch

    async def handle_audio_frame(self, pcm16: bytes, *, mode: str = "vad") -> None:
        vad_ev = self.vad.process(pcm16)
        if vad_ev.event == "speech_start":
            if self._active_task and not self._active_task.done():
                await self.interrupt(reason="vad_barge_in")
            await self.emit_json({"type": "vad.state", "speaking": True, "rms_dbfs": vad_ev.rms_dbfs, "epoch": self._epoch})
        elif vad_ev.event == "speech_end" and mode == "vad":
            await self.emit_json({"type": "vad.state", "speaking": False, "rms_dbfs": vad_ev.rms_dbfs, "epoch": self._epoch})
            await self.start_audio_turn(vad_ev.utterance_pcm, vad_ms=vad_ev.duration_ms)

    async def flush_ptt_audio(self) -> None:
        vad_ev = self.vad.flush()
        if vad_ev.utterance_pcm:
            await self.start_audio_turn(vad_ev.utterance_pcm, vad_ms=vad_ev.duration_ms)

    async def start_audio_turn(self, pcm16: bytes, *, vad_ms: float = 0.0) -> asyncio.Task[None]:
        self._epoch += 1
        epoch = self._epoch
        self._cancel_event = asyncio.Event()
        cancel_ev = self._cancel_event
        task = asyncio.create_task(self._run_turn(epoch=epoch, cancel_ev=cancel_ev, audio_pcm=pcm16, text_input=None, vad_ms=vad_ms))
        self._active_task = task
        return task

    async def start_text_turn(self, text: str) -> asyncio.Task[None]:
        if self._active_task and not self._active_task.done():
            await self.interrupt(reason="new_input")
        self._epoch += 1
        epoch = self._epoch
        self._cancel_event = asyncio.Event()
        cancel_ev = self._cancel_event
        task = asyncio.create_task(self._run_turn(epoch=epoch, cancel_ev=cancel_ev, audio_pcm=None, text_input=text.strip(), vad_ms=0.0))
        self._active_task = task
        return task

    def _stale(self, epoch: int, cancel_ev: asyncio.Event) -> bool:
        return epoch != self._epoch or cancel_ev.is_set()

    async def _run_stt(self, pcm16: bytes, trace_id: str) -> tuple[str, str, bool, float]:
        t0 = time.perf_counter()
        primary, fallback = self.providers.get_stt()
        breaker = self.providers.breakers["stt"]
        try:
            breaker.before_call()
            with traced_span("stt.transcribe", trace_id=trace_id, attributes={"provider": primary.name}):
                res = await primary.transcribe(pcm16)
            breaker.record_success()
            return res.text, res.provider, False, (time.perf_counter() - t0) * 1000.0
        except Exception as exc:
            breaker.record_failure(str(exc))
            with traced_span("stt.fallback", trace_id=trace_id, attributes={"provider": fallback.name, "error": str(exc)}):
                res = await fallback.transcribe(pcm16)
            return res.text, res.provider, True, (time.perf_counter() - t0) * 1000.0

    async def _run_tts_clause(self, text: str, trace_id: str) -> tuple[bytes, str, str, bool]:
        primary, fallback = self.providers.get_tts()
        breaker = self.providers.breakers["tts"]
        try:
            breaker.before_call()
            with traced_span("tts.synthesize", trace_id=trace_id, attributes={"provider": primary.name, "chars": len(text)}):
                chunk = await primary.synthesize(text)
            breaker.record_success()
            return chunk.data, chunk.mime_type, chunk.provider, False
        except Exception as exc:
            breaker.record_failure(str(exc))
            with traced_span("tts.fallback", trace_id=trace_id, attributes={"provider": fallback.name, "error": str(exc)}):
                chunk = await fallback.synthesize(text)
            return chunk.data, chunk.mime_type, chunk.provider, True

    async def _run_turn(
        self,
        *,
        epoch: int,
        cancel_ev: asyncio.Event,
        audio_pcm: bytes | None,
        text_input: str | None,
        vad_ms: float,
    ) -> None:
        trace_id = new_trace_id()
        trace_id_var.set(trace_id)
        tenant_id_var.set(self.user.tenant_id)
        session_id_var.set(self.session_id)

        turn_t0 = time.perf_counter()
        waterfall = TurnWaterfall(epoch=epoch, trace_id=trace_id, vad_ms=vad_ms)

        try:
            # 1) Speech-to-Text
            if audio_pcm is not None:
                user_text, stt_provider, stt_fb, stt_ms = await self._run_stt(audio_pcm, trace_id)
                waterfall.stt_ms = stt_ms
                waterfall.providers["stt"] = stt_provider
                waterfall.fallback_used["stt"] = stt_fb
                if self._stale(epoch, cancel_ev):
                    return
                if not user_text.strip():
                    await self.emit_json({"type": "stt.final", "epoch": epoch, "text": "", "redacted_text": "", "latency_ms": round(stt_ms, 2), "provider": stt_provider})
                    return
            else:
                user_text = text_input or ""
                waterfall.providers["stt"] = "text-input"
                waterfall.fallback_used["stt"] = False

            # 2 & 3) LangGraph Multi-Agent Orchestrator: Intent || Context || Security -> RAG Engine (Qdrant/Hybrid)
            self.orchestrator.set_redact_pii(self.redact_pii_enabled)
            orch_state = OrchestratorState(
                session_id=self.session_id,
                tenant_id=self.user.tenant_id,
                trace_id=trace_id,
                raw_user_text=user_text,
                history=list(self.history),
                session_context=dict(self.session_state),
            )
            with traced_span("orchestrator.langgraph", trace_id=trace_id):
                orch_state = await self.orchestrator.run_turn_analysis(orch_state)

            intent = orch_state.intent
            if intent not in ("customer_authentication", "general_support"):
                self.db.execute("UPDATE voice_sessions SET primary_intent = ? WHERE session_id = ? AND primary_intent IS NULL", (intent, self.session_id))

            stored_user_text = orch_state.sanitized_text
            pii_count = orch_state.pii_redactions
            guardrail_blocked = orch_state.guardrail_blocked
            guardrail_flags = orch_state.guardrail_flags
            guardrail_msg = orch_state.security_message
            waterfall.rag_ms = orch_state.rag_ms
            hit_dicts = orch_state.rag_hits
            metrics.observe("voxora_stage_latency_ms", waterfall.rag_ms, labels={"stage": "rag"})

            await self.emit_json(
                {
                    "type": "orchestrator.trace",
                    "epoch": epoch,
                    "engine": "LangGraph-StateGraph",
                    "intent": intent,
                    "confidence": orch_state.intent_confidence,
                    "entities": orch_state.extracted_entities,
                    "rag_backend": orch_state.rag_backend,
                    "cache_backend": self.session_cache.backend_name,
                    "nodes": [n.to_dict() for n in orch_state.node_traces],
                }
            )

            await self.emit_json(
                {
                    "type": "stt.final",
                    "epoch": epoch,
                    "intent": intent,
                    "text": stored_user_text,
                    "redacted_text": stored_user_text,
                    "pii_redactions": pii_count,
                    "customer_verified": orch_state.customer_verified,
                    "latency_ms": round(waterfall.stt_ms, 2),
                    "provider": waterfall.providers["stt"],
                }
            )
            metrics.observe("voxora_stage_latency_ms", waterfall.stt_ms, labels={"stage": "stt"})

            if guardrail_flags:
                await self.emit_json({"type": "guardrail.alert", "epoch": epoch, "flags": guardrail_flags, "risk_score": orch_state.guardrail_risk, "blocked": guardrail_blocked})
                self.audit.append(
                    tenant_id=self.user.tenant_id,
                    actor=self.user.email,
                    action="guardrail.prompt_injection",
                    resource=self.session_id,
                    risk_tier="high",
                    outcome="blocked" if guardrail_blocked else "warned",
                    details={"flags": guardrail_flags, "risk_score": orch_state.guardrail_risk, "trace_id": trace_id},
                )
                self.event_bus.publish("guardrail.alert", self.user.tenant_id, trace_id, {"session_id": self.session_id, "flags": guardrail_flags})

            self.history.append({"role": "user", "content": stored_user_text})
            self._persist_turn(epoch, "user", intent, stored_user_text, pii_count, [], [], {}, guardrail_flags)
            if self._stale(epoch, cancel_ev):
                return
            await self.emit_json({"type": "rag.citations", "epoch": epoch, "latency_ms": round(waterfall.rag_ms, 2), "hits": hit_dicts})

            # 4) Agent / Tool execution / Clause-streamed TTS
            tool_results_list: list[dict[str, Any]] = []
            full_reply_parts: list[str] = []
            clause_buffer = ""
            clause_idx = 0
            llm_t0 = time.perf_counter()
            first_token_seen = False
            first_audio_sent = False
            llm_provider_used = ""
            llm_fb = False
            tts_provider_used = ""
            tts_fb = False

            if guardrail_blocked:
                reply_text = guardrail_msg
                full_reply_parts.append(reply_text)
                waterfall.providers["llm"] = "guardrail-policy"
                await self.emit_json({"type": "llm.delta", "epoch": epoch, "delta": reply_text})
                if self.speak_enabled and not self._stale(epoch, cancel_ev):
                    data, mime, tts_p, fb = await self._run_tts_clause(reply_text, trace_id)
                    tts_provider_used, tts_fb = tts_p, fb
                    if data and not self._stale(epoch, cancel_ev):
                        await self.emit_json({"type": "tts.meta", "epoch": epoch, "clause_index": 0, "mime_type": mime, "provider": tts_p, "fallback_used": fb})
                        await self.emit_bytes(data)
                        waterfall.tts_ttfa_ms = (time.perf_counter() - turn_t0) * 1000.0
                        clause_idx = 1
            else:
                primary_llm, fallback_llm = self.providers.get_llm()
                llm_breaker = self.providers.breakers["llm"]
                schemas = self.tools.list_schemas()

                async def _exec_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
                    t_tool0 = time.perf_counter()
                    await self.emit_json({"type": "tool.call", "epoch": epoch, "name": name, "args": args})
                    t_ctx = ToolContext(
                        user=self.user,
                        session_id=self.session_id,
                        trace_id=trace_id,
                        db=self.db,
                        audit=self.audit,
                        verified_customer_id=self.session_state.get("verified_customer_id"),
                    )
                    res = await self.tools.execute(name, args, t_ctx)
                    waterfall.tool_ms += (time.perf_counter() - t_tool0) * 1000.0
                    tool_results_list.append(res)

                    # Update live session auth & order context + recall access-controlled past memory
                    if name == "authenticate_customer" and res.get("ok") and res.get("data", {}).get("authorized"):
                        cid = res["data"]["customer_id"]
                        self.session_state["verified_customer_id"] = cid
                        self.session_state["verified_customer_name"] = res["data"]["full_name"]
                        past_memories = self.memory.recall(tenant_id=self.user.tenant_id, verified_customer_id=cid, limit=3)
                        self.session_state["past_memories"] = past_memories
                        await self.emit_json({"type": "auth.verified", "customer": res["data"], "recalled_memories": past_memories})
                    elif name == "get_customer_orders" and res.get("ok"):
                        orders = res.get("data", {}).get("orders", [])
                        if orders:
                            self.session_state["last_order"] = orders[0]
                    elif name == "update_delivery_address" and res.get("ok") and self.session_state.get("verified_customer_id"):
                        self.memory.record(
                            tenant_id=self.user.tenant_id,
                            customer_id=self.session_state["verified_customer_id"],
                            source_session_id=self.session_id,
                            memory_type="address_update",
                            summary=f"Updated delivery address on {res['data'].get('order_id')} to {res['data'].get('new_address')}.",
                        )

                    await self.emit_json({"type": "tool.result", "epoch": epoch, **res})
                    return res

                async def _speak_clause(text_piece: str) -> None:
                    nonlocal clause_idx, first_audio_sent, tts_provider_used, tts_fb
                    data, mime, tts_p, fb = await self._run_tts_clause(text_piece, trace_id)
                    tts_provider_used, tts_fb = tts_p, fb
                    if data and not self._stale(epoch, cancel_ev):
                        if not first_audio_sent:
                            first_audio_sent = True
                            waterfall.tts_ttfa_ms = (time.perf_counter() - turn_t0) * 1000.0
                        await self.emit_json({"type": "tts.meta", "epoch": epoch, "clause_index": clause_idx, "mime_type": mime, "provider": tts_p, "fallback_used": fb})
                        await self.emit_bytes(data)
                        clause_idx += 1

                async def _consume(adapter) -> None:
                    nonlocal first_token_seen, llm_provider_used, clause_buffer
                    llm_provider_used = adapter.name
                    auth_just_succeeded = False
                    auth_failed_reason = ""
                    fetched_order: dict[str, Any] | None = None

                    kwargs: dict[str, Any] = dict(
                        user_text=user_text,
                        history=self.history[:-1],
                        rag_hits=hit_dicts,
                        tool_schemas=schemas,
                        tenant_id=self.user.tenant_id,
                        user_email=self.user.email,
                    )
                    if hasattr(adapter, "stream_turn") and adapter.name == "voxora-ecommerce-agent":
                        kwargs["session_state"] = self.session_state

                    async for ev in adapter.stream_turn(**kwargs):
                        if self._stale(epoch, cancel_ev):
                            return
                        if ev.kind == "tool_call":
                            res = await _exec_tool(ev.tool_name, ev.tool_args)
                            if ev.tool_name == "authenticate_customer":
                                if res.get("ok") and res.get("data", {}).get("authorized"):
                                    auth_just_succeeded = True
                                else:
                                    auth_failed_reason = res.get("data", {}).get("reason", "Verification failed.")
                            elif ev.tool_name == "get_customer_orders" and res.get("ok"):
                                orders = res.get("data", {}).get("orders", [])
                                if orders:
                                    fetched_order = orders[0]
                        elif ev.kind == "text" and ev.text:
                            if auth_failed_reason:
                                continue  # Override generic message below
                            if auth_just_succeeded and fetched_order is not None:
                                continue  # Replace with live order & policy summary below
                            if not first_token_seen:
                                first_token_seen = True
                                waterfall.llm_ttft_ms = (time.perf_counter() - llm_t0) * 1000.0
                            full_reply_parts.append(ev.text)
                            clause_buffer += ev.text
                            await self.emit_json({"type": "llm.delta", "epoch": epoch, "delta": ev.text})
                            if self.speak_enabled:
                                m = _CLAUSE_SPLIT_RE.search(clause_buffer)
                                if m and len(clause_buffer[: m.end()].strip()) >= 18:
                                    c = clause_buffer[: m.end()].strip()
                                    clause_buffer = clause_buffer[m.end() :]
                                    await _speak_clause(c)

                    # Dynamic post-auth policy check & natural voice summary (Steps 5, 6, 7!)
                    if auth_failed_reason:
                        msg = f"I could not verify your identity: {auth_failed_reason} Please double-check your email and 4-digit PIN."
                        full_reply_parts.clear()
                        full_reply_parts.append(msg)
                        await self.emit_json({"type": "llm.delta", "epoch": epoch, "delta": msg})
                        if self.speak_enabled and not self._stale(epoch, cancel_ev):
                            await _speak_clause(msg)
                    elif auth_just_succeeded and fetched_order is not None:
                        pol = await _exec_tool("check_address_change_eligibility", {"order_id": fetched_order["order_id"]})
                        pdata = pol.get("data", {})
                        cname = self.session_state.get("verified_customer_name", "there")
                        st = fetched_order["status"]
                        if pdata.get("address_change_allowed"):
                            msg = (
                                f"Thank you, {cname}. Your order {fetched_order['order_id']} for the {fetched_order['product_name']} "
                                f"is currently {st} with {fetched_order['carrier']}, estimated delivery {fetched_order['estimated_delivery']}. "
                                "Because it has not shipped yet, a free delivery address change is allowed. Please tell me the new shipping address."
                            )
                        else:
                            await _exec_tool(
                                "escalate_to_human_agent",
                                {
                                    "queue": "logistics-tier2",
                                    "reason": f"Address change requested on {st} order {fetched_order['order_id']}",
                                    "summary": f"Verified customer {cname} asked to track & reroute {fetched_order['order_id']} ({fetched_order['product_name']}). Already {st} with {fetched_order['carrier']}.",
                                    "severity": "P2",
                                    "order_id": fetched_order["order_id"],
                                },
                            )
                            msg = (
                                f"Thank you, {cname}. Your order {fetched_order['order_id']} for the {fetched_order['product_name']} "
                                f"is already {st} with {fetched_order['carrier']}, estimated delivery {fetched_order['estimated_delivery']}. "
                                "Because it is already in carrier custody, direct address modification is not allowed. "
                                "I have escalated a carrier intercept request to our Logistics Tier-2 team with your full summary."
                            )
                        waterfall.llm_ttft_ms = (time.perf_counter() - llm_t0) * 1000.0
                        full_reply_parts.clear()
                        full_reply_parts.append(msg)
                        await self.emit_json({"type": "llm.delta", "epoch": epoch, "delta": msg})
                        if self.speak_enabled and not self._stale(epoch, cancel_ev):
                            await _speak_clause(msg)

                try:
                    llm_breaker.before_call()
                    with traced_span("llm.stream_turn", trace_id=trace_id, attributes={"provider": primary_llm.name}):
                        await _consume(primary_llm)
                    llm_breaker.record_success()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    llm_breaker.record_failure(str(exc))
                    llm_fb = True
                    full_reply_parts.clear()
                    clause_buffer = ""
                    tool_results_list.clear()
                    with traced_span("llm.fallback", trace_id=trace_id, attributes={"provider": fallback_llm.name, "error": str(exc)}):
                        await _consume(fallback_llm)

                if self.speak_enabled and clause_buffer.strip() and not self._stale(epoch, cancel_ev):
                    await _speak_clause(clause_buffer.strip())

                waterfall.providers["llm"] = llm_provider_used
                waterfall.fallback_used["llm"] = llm_fb

            if self._stale(epoch, cancel_ev):
                return

            waterfall.providers["tts"] = tts_provider_used or ("disabled" if not self.speak_enabled else "none")
            waterfall.fallback_used["tts"] = tts_fb
            waterfall.llm_total_ms = (time.perf_counter() - llm_t0) * 1000.0
            waterfall.e2e_ms = (time.perf_counter() - turn_t0) * 1000.0

            final_reply = "".join(full_reply_parts).strip()
            reply_pii = redact_pii(final_reply, include_emails=False) if self.redact_pii_enabled else None
            stored_reply = reply_pii.redacted_text if reply_pii else final_reply

            self.history.append({"role": "assistant", "content": stored_reply})
            self._persist_turn(epoch, "assistant", intent, stored_reply, reply_pii.count if reply_pii else 0, hit_dicts, tool_results_list, waterfall.to_dict(), guardrail_flags)
            self.session_cache.set(self.session_id, self.session_state, ttl_s=3600)
            self.db.execute("UPDATE voice_sessions SET turn_count = turn_count + 1 WHERE session_id = ?", (self.session_id,))

            # Token & API cost tracking (Phase 4 & Phase 8 usage reporting)
            prompt_tokens = max(1, int(len(user_text + " ".join(h["snippet"] for h in hit_dicts[:3])) / 4))
            completion_tokens = max(1, int(len(stored_reply) / 4))
            total_tokens = prompt_tokens + completion_tokens
            llm_name = waterfall.providers.get("llm", "local")
            cost_per_1k = 0.0005 if "gemini" in llm_name else (0.001 if "openai" in llm_name else 0.0)
            est_cost = round((total_tokens / 1000.0) * cost_per_1k, 6)
            self.db.execute(
                """
                INSERT INTO token_usage (usage_id, session_id, tenant_id, provider, prompt_tokens, completion_tokens, total_tokens, estimated_cost_usd, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (f"use-{uuid.uuid4().hex[:10]}", self.session_id, self.user.tenant_id, llm_name, prompt_tokens, completion_tokens, total_tokens, est_cost, utc_now_iso()),
            )

            # Publish canonical Kafka lifecycle events (Phase 7)
            if epoch == 1:
                self.event_bus.publish("conversation.started", self.user.tenant_id, trace_id, {"session_id": self.session_id})
            self.event_bus.publish("transcription.completed", self.user.tenant_id, trace_id, {"session_id": self.session_id, "epoch": epoch})
            self.event_bus.publish("intent.detected", self.user.tenant_id, trace_id, {"session_id": self.session_id, "intent": intent, "confidence": orch_state.intent_confidence})

            metrics.inc("voxora_voice_turns_total", labels={"tenant": self.user.tenant_id})
            metrics.observe("voxora_stage_latency_ms", waterfall.rag_ms, labels={"stage": "rag"})
            metrics.observe("voxora_stage_latency_ms", waterfall.llm_ttft_ms, labels={"stage": "llm_ttft"})
            metrics.observe("voxora_stage_latency_ms", waterfall.tts_ttfa_ms, labels={"stage": "tts_ttfa"})
            metrics.observe("voxora_stage_latency_ms", waterfall.e2e_ms, labels={"stage": "e2e"})

            await self.emit_json(
                {
                    "type": "llm.final",
                    "epoch": epoch,
                    "text": stored_reply,
                    "redacted_text": stored_reply,
                    "ttft_ms": round(waterfall.llm_ttft_ms, 2),
                    "total_ms": round(waterfall.llm_total_ms, 2),
                    "provider": waterfall.providers["llm"],
                    "fallback_used": llm_fb,
                }
            )
            await self.emit_json({"type": "tts.done", "epoch": epoch, "clauses": clause_idx, "ttfa_ms": round(waterfall.tts_ttfa_ms, 2)})
            await self.emit_json({"type": "turn.metrics", **waterfall.to_dict(), "guardrails": guardrail_flags})

            self.event_bus.publish(
                "turn.completed",
                self.user.tenant_id,
                trace_id,
                {"session_id": self.session_id, "epoch": epoch, "intent": intent, "e2e_ms": round(waterfall.e2e_ms, 2)},
            )

        except asyncio.CancelledError:
            logger.info("Turn cancelled due to barge-in", extra={"fields": {"epoch": epoch}})
            return
        except Exception as exc:
            logger.exception("Voice turn error", extra={"fields": {"epoch": epoch, "error": str(exc)}})
            await self.emit_json({"type": "error", "code": "turn_failed", "message": str(exc), "recoverable": True})

    def _persist_turn(
        self,
        epoch: int,
        role: str,
        intent: str,
        content_redacted: str,
        pii_count: int,
        citations: list[dict[str, Any]],
        tool_calls: list[dict[str, Any]],
        waterfall: dict[str, Any],
        guardrail_flags: list[str],
    ) -> None:
        self.db.execute(
            """
            INSERT INTO session_turns (
                turn_id, session_id, tenant_id, epoch, role, intent, content_redacted,
                raw_pii_count, citations_json, tool_calls_json, waterfall_json,
                guardrail_flags_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"trn-{uuid.uuid4().hex[:10]}",
                self.session_id,
                self.user.tenant_id,
                epoch,
                role,
                intent,
                content_redacted,
                pii_count,
                json_dumps(citations),
                json_dumps(tool_calls),
                json_dumps(waterfall),
                json_dumps(guardrail_flags),
                utc_now_iso(),
            ),
        )

import { apiFetch } from "/static/js/api.js";

export async function renderDistributedView(container, ctx) {
  const { el, showToast, user } = ctx;
  const isAdmin = user.role === "admin";
  let timer = null;

  const breakerGrid = el("div", { class: "grid-3" });
  const infraGrid = el("div", { class: "grid-3" });
  const workersGrid = el("div", { class: "grid-3" });
  const providerBar = el("div", { class: "row" });
  const queueKpis = el("div", { class: "grid-3" });
  const latencyHost = el("div", { class: "table-wrap" });
  const tracesHost = el("div", { class: "table-wrap" });
  const eventsHost = el("div", { class: "table-wrap" });

  async function refresh() {
    const data = await apiFetch("/api/v1/distributed/state");
    const breakers = data.providers.breakers || {};
    const adapters = data.providers.active_adapters || {};

    breakerGrid.replaceChildren(
      ...["stt", "llm", "tts"].map((stage) => {
        const b = breakers[stage] || {};
        const a = adapters[stage] || {};
        const stCls = b.state === "CLOSED" ? "badge-ok" : b.state === "HALF_OPEN" ? "badge-warn" : "badge-danger";
        return el("div", { class: "panel" }, [
          el("div", { class: "panel-title" }, [
            el("span", { text: `${stage.toUpperCase()} Circuit Breaker` }),
            el("span", { class: `badge ${stCls}`, text: b.state }),
          ]),
          el("div", { class: "muted mono", text: `Primary: ${a.primary}` }),
          el("div", { class: "muted mono", text: `Fallback: ${a.fallback}` }),
          el("div", { class: "score-row" }, [
            el("span", { text: `OK: ${b.total_successes}` }),
            el("span", { text: `Fail: ${b.total_failures}` }),
            el("span", { text: `Failovers: ${b.total_failovers}` }),
          ]),
          b.last_error ? el("div", { class: "muted", style: "font-size:11.5px;color:var(--warn)", text: b.last_error }) : null,
          isAdmin
            ? el("div", { class: "row" }, [
                el("button", {
                  type: "button",
                  class: "btn btn-danger btn-sm",
                  text: "Inject Fault",
                  onClick: async () => {
                    await apiFetch(`/api/v1/distributed/breakers/${stage}/fault`, { method: "POST", body: { count: 2, trip_immediately: true } });
                    showToast(`${stage.toUpperCase()} breaker tripped OPEN — failover active!`, "info");
                    refresh();
                  },
                }),
                el("button", {
                  type: "button",
                  class: "btn btn-ok btn-sm",
                  text: "Reset",
                  onClick: async () => {
                    await apiFetch(`/api/v1/distributed/breakers/${stage}/reset`, { method: "POST" });
                    showToast(`${stage.toUpperCase()} breaker reset to CLOSED`, "ok");
                    refresh();
                  },
                }),
              ])
            : null,
        ]);
      })
    );

    const cfg = data.providers.configured || {};
    const llmSel = el("select", { style: "width:auto", disabled: !isAdmin }, [
      el("option", { value: "local", selected: cfg.llm === "local", text: "LLM: Local Deterministic Agent" }),
      el("option", { value: "gemini", selected: cfg.llm === "gemini", text: `LLM: Gemini 4 Hydrogen${cfg.gemini_key_present ? "" : " (needs key)"}` }),
      el("option", { value: "openai_compat", selected: cfg.llm === "openai_compat", text: "LLM: OpenAI-Compat (Ollama/vLLM)" }),
    ]);
    const ttsSel = el("select", { style: "width:auto", disabled: !isAdmin }, [
      el("option", { value: "edge", selected: cfg.tts === "edge", text: "TTS: Edge-TTS Neural" }),
      el("option", { value: "synth", selected: cfg.tts === "synth", text: "TTS: Offline WAV Synth" }),
    ]);
    providerBar.replaceChildren(
      llmSel,
      ttsSel,
      isAdmin
        ? el("button", {
            type: "button",
            class: "btn btn-primary btn-sm",
            text: "Apply Providers",
            onClick: async () => {
              await apiFetch("/api/v1/distributed/providers", { method: "POST", body: { llm: llmSel.value, tts: ttsSel.value } });
              showToast("Voice pipeline adapters updated live", "ok");
              refresh();
            },
          })
        : el("span", { class: "muted", text: "Admin role required to switch providers or inject chaos faults." })
    );

    const infra = data.infrastructure || {};
    infraGrid.replaceChildren(
      el("div", { class: "kpi-card" }, [el("span", { class: "micro-label", text: "Transport (WebRTC / LiveKit)" }), el("strong", { class: "mono", text: infra.transport?.backend || "websocket" }), el("span", { class: "muted", text: "POST /api/v1/livekit/token ready" })]),
      el("div", { class: "kpi-card" }, [el("span", { class: "micro-label", text: "Vector Database (Qdrant)" }), el("strong", { class: "mono", text: infra.vector_db?.backend || "embedded-hybrid-rrf" }), el("span", { class: "muted", text: `Collection: ${infra.vector_db?.collection || "voxora_policies"}` })]),
      el("div", { class: "kpi-card" }, [el("span", { class: "micro-label", text: "Cache / DB / Broker" }), el("strong", { class: "mono", text: `${infra.session_cache?.backend || "memory"} · ${infra.persistent_db?.backend || "sqlite-wal"}` }), el("span", { class: "muted", text: `Broker: ${infra.event_broker?.backend || "kafka-compat"}` })])
    );

    const sw = data.worker?.specialized_workers || {};
    workersGrid.replaceChildren(
      el("div", { class: "kpi-card" }, [el("span", { class: "micro-label", text: "Analytics Worker" }), el("span", { class: "kpi-value", text: String(sw["analytics-worker"]?.processed ?? 0) }), el("span", { class: "muted", text: "Topic: voxora.calls.events" })]),
      el("div", { class: "kpi-card" }, [el("span", { class: "micro-label", text: "Notification Worker" }), el("span", { class: "kpi-value", text: String(sw["notification-worker"]?.sent_count ?? 0) }), el("span", { class: "muted", text: "Topic: voxora.notifications.events" })]),
      el("div", { class: "kpi-card" }, [el("span", { class: "micro-label", text: "Logging Worker" }), el("span", { class: "kpi-value", text: String(sw["logging-worker"]?.indexed_count ?? 0) }), el("span", { class: "muted", text: "Topic: voxora.security.events" })])
    );

    const counts = data.event_bus?.counts || {};
    queueKpis.replaceChildren(
      el("div", { class: "kpi-card" }, [el("span", { class: "micro-label", text: `Event Bus (${data.event_bus.backend})` }), el("span", { class: "kpi-value", text: `${counts.completed || 0}` }), el("span", { class: "muted", text: `completed · ${counts.pending || 0} pending` })]),
      el("div", { class: "kpi-card" }, [el("span", { class: "micro-label", text: "Dead-Letter Queue (DLQ)" }), el("span", { class: "kpi-value", style: counts.dead_letter ? "color:var(--danger)" : "", text: `${counts.dead_letter || 0}` }), el("span", { class: "muted", text: "events awaiting replay" })]),
      el("div", { class: "kpi-card" }, [el("span", { class: "micro-label", text: "Active Worker" }), el("span", { class: "kpi-value", text: `${data.worker.processed_this_process}` }), el("span", { class: "muted mono", text: data.worker.worker_id })])
    );

    const latEntries = Object.entries(data.latencies || {});
    latencyHost.replaceChildren(
      latEntries.length
        ? el("table", {}, [
            el("thead", {}, [el("tr", {}, ["Stage", "Count", "P50 (ms)", "P95 (ms)", "P99 (ms)", "Avg (ms)"].map((h) => el("th", { text: h })))]),
            el("tbody", {}, latEntries.map(([k, v]) => el("tr", {}, [
              el("td", { class: "mono", text: k }),
              el("td", { text: String(v.count) }),
              el("td", { class: "mono", text: String(v.p50) }),
              el("td", { class: "mono", text: String(v.p95) }),
              el("td", { class: "mono", text: String(v.p99) }),
              el("td", { class: "mono", text: String(v.avg) }),
            ]))),
          ])
        : el("p", { class: "muted", text: "No latency observations yet. Run a turn in Voice Copilot Studio." })
    );

    const recentEvts = data.event_bus?.recent || [];
    eventsHost.replaceChildren(
      recentEvts.length
        ? el("table", {}, [
            el("thead", {}, [el("tr", {}, ["Event ID", "Type", "Status", "Attempts", "Trace", "Error"].map((h) => el("th", { text: h })))]),
            el("tbody", {}, recentEvts.slice(0, 12).map((ev) => el("tr", {}, [
              el("td", { class: "mono", text: ev.event_id }),
              el("td", { class: "mono", text: ev.event_type }),
              el("td", {}, [el("span", { class: `badge ${ev.status === "completed" ? "badge-ok" : ev.status === "dead_letter" ? "badge-danger" : "badge-warn"}`, text: ev.status })]),
              el("td", { text: `${ev.attempts}/${ev.max_attempts}` }),
              el("td", { class: "mono", text: ev.trace_id }),
              el("td", { class: "muted", text: ev.last_error || "—" }),
            ]))),
          ])
        : el("p", { class: "muted", text: "No domain events published yet." })
    );

    const traces = data.traces || [];
    tracesHost.replaceChildren(
      traces.length
        ? el("table", {}, [
            el("thead", {}, [el("tr", {}, ["Trace ID", "Span", "Status", "Duration"].map((h) => el("th", { text: h })))]),
            el("tbody", {}, traces.slice(0, 14).map((s) => el("tr", {}, [
              el("td", { class: "mono", text: s.trace_id }),
              el("td", { class: "mono", text: s.name }),
              el("td", {}, [el("span", { class: `badge ${s.status === "OK" ? "badge-ok" : "badge-danger"}`, text: s.status })]),
              el("td", { class: "mono", text: `${s.duration_ms} ms` }),
            ]))),
          ])
        : el("p", { class: "muted", text: "No OpenTelemetry spans recorded yet." })
    );
  }

  container.append(
    el("div", { class: "panel" }, [
      el("div", { class: "panel-title" }, [
        el("span", { text: "Hot-Swappable Pipeline Providers" }),
        el("button", { type: "button", class: "btn btn-sm", text: "Refresh", onClick: refresh }),
      ]),
      providerBar,
    ]),
    breakerGrid,
    infraGrid,
    workersGrid,
    queueKpis,
    el("div", { class: "panel" }, [
      el("div", { class: "panel-title" }, [
        el("span", { text: "Async Event Queue & DLQ" }),
        isAdmin
          ? el("div", { class: "row" }, [
              el("button", {
                type: "button",
                class: "btn btn-danger btn-sm",
                text: "Publish Poison Event",
                onClick: async () => {
                  await apiFetch("/api/v1/distributed/dlq/publish-poison", { method: "POST" });
                  showToast("Poison event published — retries will route it to DLQ", "info");
                  setTimeout(refresh, 900);
                },
              }),
              el("button", {
                type: "button",
                class: "btn btn-ok btn-sm",
                text: "Replay DLQ",
                onClick: async () => {
                  const res = await apiFetch("/api/v1/distributed/dlq/replay", { method: "POST" });
                  showToast(`Replayed ${res.replayed} event(s) from DLQ`, "ok");
                  refresh();
                },
              }),
            ])
          : null,
      ]),
      eventsHost,
    ]),
    el("div", { class: "grid-2" }, [
      el("div", { class: "panel" }, [el("div", { class: "panel-title", text: "Stage Latency Percentiles" }), latencyHost]),
      el("div", { class: "panel" }, [el("div", { class: "panel-title", text: "Recent OpenTelemetry Spans" }), tracesHost]),
    ])
  );

  await refresh();
  timer = setInterval(() => refresh().catch(() => {}), 4000);
  return () => { if (timer) clearInterval(timer); };
}

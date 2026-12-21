import { apiFetch } from "/static/js/api.js";

export async function renderOrdersView(container, ctx) {
  const { el, openDialog } = ctx;
  const kpiRow = el("div", { class: "grid-3" });
  const usageRow = el("div", { class: "grid-3" });
  const ordersHost = el("div", { class: "table-wrap" });
  const reportsHost = el("div", { class: "table-wrap" });
  const historyHost = el("div", { class: "table-wrap" });

  function statusBadge(st) {
    const cls = st === "delivered" ? "badge-ok" : st === "shipped" ? "badge-accent" : st === "processing" ? "badge-warn" : st === "cancelled" ? "badge-danger" : "badge-neutral";
    return el("span", { class: `badge ${cls}`, text: st.replace("_", " ") });
  }

  async function refresh() {
    const [ordData, rptData, usageData] = await Promise.all([
      apiFetch("/api/v1/orders"),
      apiFetch("/api/v1/analytics/reports"),
      apiFetch("/api/v1/analytics/usage"),
    ]);

    const u = usageData.usage || {};
    const sent = usageData.sentiment_breakdown || {};
    const sentSummary = Object.entries(sent).map(([k, v]) => `${k}: ${v}`).join(" · ") || "No calls yet";
    usageRow.replaceChildren(
      el("div", { class: "kpi-card" }, [
        el("span", { class: "micro-label", text: "AI Token Usage" }),
        el("span", { class: "kpi-value", text: `${u.total_tokens || 0}` }),
        el("span", { class: "muted", text: `Prompt ${u.prompt_tokens || 0} · Out ${u.completion_tokens || 0}` }),
      ]),
      el("div", { class: "kpi-card" }, [
        el("span", { class: "micro-label", text: "Estimated LLM Cost" }),
        el("span", { class: "kpi-value", text: `$${(u.estimated_cost_usd || 0).toFixed(4)}` }),
        el("span", { class: "muted", text: `${u.turns || 0} tracked AI turn(s)` }),
      ]),
      el("div", { class: "kpi-card" }, [
        el("span", { class: "micro-label", text: "Sentiment Breakdown" }),
        el("strong", { style: "margin-top:6px;font-size:14px", text: sentSummary }),
        el("span", { class: "muted", text: "Worker-scored post-call sentiment" }),
      ])
    );

    const history = usageData.call_history || [];
    historyHost.replaceChildren(
      history.length
        ? el("table", {}, [
            el("thead", {}, [el("tr", {}, ["Session", "Caller", "Status", "Intent", "Turns", "Barge-ins", "QA", "Risk"].map((h) => el("th", { text: h })))]),
            el("tbody", {}, history.map((s) => el("tr", {}, [
              el("td", { class: "mono", text: s.session_id }),
              el("td", { text: s.caller_email }),
              el("td", {}, [statusBadge(s.status)]),
              el("td", { class: "mono", text: s.primary_intent || "—" }),
              el("td", { text: String(s.turn_count || 0) }),
              el("td", { text: String(s.barge_in_count || 0) }),
              el("td", { class: "mono", text: s.qa_score != null ? String(s.qa_score) : "—" }),
              el("td", {}, [el("span", { class: `badge ${s.escalation_risk === "high" ? "badge-danger" : s.escalation_risk === "medium" ? "badge-warn" : "badge-ok"}`, text: s.escalation_risk || "low" })]),
            ]))),
          ])
        : el("p", { class: "muted", text: "No call history recorded yet." })
    );

    const kpis = rptData.kpis || {};
    kpiRow.replaceChildren(
      el("div", { class: "kpi-card" }, [
        el("span", { class: "micro-label", text: "Calls Analyzed" }),
        el("span", { class: "kpi-value", text: String(kpis.total_reports || 0) }),
        el("span", { class: "muted", text: `Avg QA: ${kpis.avg_qa_score || 0}/100` }),
      ]),
      el("div", { class: "kpi-card" }, [
        el("span", { class: "micro-label", text: "Autonomous Containment" }),
        el("span", { class: "kpi-value", text: `${kpis.containment_rate_pct || 0}%` }),
        el("span", { class: "muted", text: "Resolved without human escalation" }),
      ]),
      el("div", { class: "kpi-card" }, [
        el("span", { class: "micro-label", text: "Predicted CSAT" }),
        el("span", { class: "kpi-value", text: `${kpis.avg_csat_prediction || 0} / 5.0` }),
        el("span", { class: "muted", text: `Avg E2E: ${kpis.avg_e2e_ms || 0} ms` }),
      ])
    );

    const orders = ordData.orders || [];
    ordersHost.replaceChildren(
      orders.length
        ? el("table", {}, [
            el("thead", {}, [el("tr", {}, ["Order", "Customer", "Item", "Status", "Address Change", "Shipping Address", "Timeline"].map((h) => el("th", { text: h })))]),
            el("tbody", {}, orders.map((o) => el("tr", {}, [
              el("td", { class: "mono", text: o.order_id }),
              el("td", {}, [el("strong", { text: o.customer_name }), el("div", { class: "muted mono", text: o.customer_email })]),
              el("td", {}, [el("div", { text: o.product_name }), el("div", { class: "muted", text: `$${o.amount_usd.toFixed(2)} · ${o.carrier}` })]),
              el("td", {}, [statusBadge(o.status)]),
              el("td", {}, [el("span", { class: `badge ${o.address_change_allowed ? "badge-ok" : "badge-danger"}`, text: o.address_change_allowed ? "Allowed" : "Blocked (Intercept)" })]),
              el("td", { text: o.shipping_address }),
              el("td", {}, [
                el("button", {
                  type: "button",
                  class: "btn btn-sm",
                  text: "Track",
                  onClick: () => openDialog(`Order Timeline · ${o.order_id}`, el("div", { class: "stack-sm" }, (o.timeline || []).map((t) =>
                    el("div", { class: "citation-card" }, [
                      el("strong", { text: t.checkpoint }),
                      el("div", { class: "muted", text: `${t.location} · ${t.event_ts.slice(0, 19).replace("T", " ")}` }),
                    ])
                  ))),
                }),
              ]),
            ]))),
          ])
        : el("p", { class: "muted", text: "No orders for this store tenant." })
    );

    const reports = rptData.reports || [];
    reportsHost.replaceChildren(
      reports.length
        ? el("table", {}, [
            el("thead", {}, [el("tr", {}, ["Session", "Primary Intent", "Auth", "Outcome", "QA / CSAT", "Actions", "Summary"].map((h) => el("th", { text: h })))]),
            el("tbody", {}, reports.map((r) => el("tr", {}, [
              el("td", { class: "mono", text: r.session_id }),
              el("td", { class: "mono", text: r.primary_intent }),
              el("td", {}, [el("span", { class: `badge ${r.customer_authenticated ? "badge-ok" : "badge-warn"}`, text: r.customer_authenticated ? "Verified" : "Unverified" })]),
              el("td", {}, [el("span", { class: `badge ${r.containment ? "badge-ok" : "badge-danger"}`, text: r.resolution_status.replaceAll("_", " ") })]),
              el("td", { class: "mono", text: `${r.qa_score} / ${r.csat_prediction}` }),
              el("td", { class: "muted mono", text: (r.actions_taken || []).join(", ") || "none" }),
              el("td", { class: "muted", style: "max-width:260px", text: r.summary }),
            ]))),
          ])
        : el("p", { class: "muted", text: "Complete a call in Live Voice Studio to generate your first post-call analytics report." })
    );
  }

  container.append(
    kpiRow,
    usageRow,
    el("div", { class: "panel" }, [
      el("div", { class: "panel-title" }, [
        el("span", { text: "Live Store Orders (Updates Instantly During Voice Calls)" }),
        el("button", { type: "button", class: "btn btn-sm", text: "Refresh", onClick: refresh }),
      ]),
      el("div", { class: "muted", text: "Demo caller PINs — Maya Sharma (processing laptop, address edit ALLOWED): maya.sharma@gmail.com / PIN 4821 · Rohan Kapoor (shipped laptop, intercept ESCALATED): rohan.kapoor@gmail.com / PIN 9104 · Alex Rivera (delivered monitor, return ELIGIBLE): alex.rivera@gmail.com / PIN 3340" }),
      ordersHost,
    ]),
    el("div", { class: "panel" }, [
      el("div", { class: "panel-title", text: "Post-Call Conversation Analytics Reports (Async Worker)" }),
      reportsHost,
    ]),
    el("div", { class: "panel" }, [
      el("div", { class: "panel-title", text: "Call History & Escalation Status" }),
      historyHost,
    ])
  );

  await refresh();
  return null;
}

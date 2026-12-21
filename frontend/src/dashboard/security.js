import { apiFetch } from "/static/js/api.js";

export async function renderSecurityView(container, ctx) {
  const { el, showToast, user } = ctx;

  const verifyResultBox = el("div", { class: "muted", text: "Click Verify Chain to recompute every SHA-256 hash from genesis." });
  const auditHost = el("div", { class: "table-wrap" });
  const piiInput = el("textarea", {
    placeholder: "Paste text containing secrets, passwords, SSNs, cards, phone numbers, or emails…",
    text: "Customer maya.sharma@gmail.com said password is Summer2026! and card 4532-1111-2222-3333 and phone 415-555-0199.",
  });
  const piiOutput = el("div", { class: "citation-card muted", text: "Redacted output will appear here." });

  async function loadAudit() {
    const data = await apiFetch("/api/v1/audit?limit=50");
    const entries = data.entries || [];
    auditHost.replaceChildren(
      entries.length
        ? el("table", {}, [
            el("thead", {}, [el("tr", {}, ["Seq", "Action", "Actor", "Risk", "Outcome", "Entry Hash"].map((h) => el("th", { text: h })))]),
            el("tbody", {}, entries.map((a) => el("tr", {}, [
              el("td", { class: "mono", text: String(a.seq) }),
              el("td", { class: "mono", text: a.action }),
              el("td", { text: a.actor }),
              el("td", {}, [el("span", { class: `badge ${a.risk_tier === "high" ? "badge-danger" : a.risk_tier === "medium" ? "badge-warn" : "badge-ok"}`, text: a.risk_tier })]),
              el("td", {}, [el("span", { class: `badge ${a.outcome === "allowed" ? "badge-ok" : "badge-danger"}`, text: a.outcome })]),
              el("td", { class: "mono", title: a.entry_hash, text: `${a.entry_hash.slice(0, 14)}…` }),
            ]))),
          ])
        : el("p", { class: "muted", text: "No audit records for this tenant yet." })
    );
  }

  async function verifyChain() {
    const res = await apiFetch("/api/v1/audit/verify");
    if (res.valid) {
      verifyResultBox.replaceChildren(
        el("span", { class: "badge badge-ok", text: `VALID · ${res.entries_checked} entries verified` }),
        el("span", { class: "mono muted", style: "margin-left:8px", text: `head: ${(res.head_hash || "").slice(0, 22)}…` })
      );
      showToast("Audit hash chain integrity verified!", "ok");
    } else {
      verifyResultBox.replaceChildren(
        el("span", { class: "badge badge-danger", text: `TAMPER DETECTED at seq ${res.broken_at_seq}: ${res.reason}` })
      );
      showToast("Audit chain tampering detected!", "danger");
    }
  }

  async function runPiiTest() {
    const res = await apiFetch("/api/v1/security/pii-test", { method: "POST", body: { text: piiInput.value, include_emails: true } });
    piiOutput.replaceChildren(
      el("div", { class: "row" }, [
        el("span", { class: "badge badge-warn", text: `${res.count} redaction(s)` }),
        ...(res.categories || []).map((c) => el("span", { class: "badge badge-neutral", text: c })),
      ]),
      el("div", { class: "mono", style: "margin-top:6px;white-space:pre-wrap", text: res.redacted_text })
    );
  }

  container.append(
    el("div", { class: "grid-2" }, [
      el("div", { class: "panel" }, [
        el("div", { class: "panel-title", text: "Tenant & RBAC Identity" }),
        el("div", { class: "stack-sm", style: "font-size:13px" }, [
          el("div", {}, [el("span", { class: "muted", text: "Tenant: " }), el("strong", { text: `${user.tenant_name} (${user.tenant_id})` })]),
          el("div", {}, [el("span", { class: "muted", text: "User: " }), el("strong", { text: user.email })]),
          el("div", {}, [el("span", { class: "muted", text: "Role: " }), el("span", { class: "badge badge-accent", text: user.role })]),
          el("p", { class: "muted", text: "To test cross-tenant isolation, sign out and sign in as VeloxGear · Admin — NovaMart's orders, escalations, and audit records are completely isolated." }),
        ]),
      ]),
      el("div", { class: "panel" }, [
        el("div", { class: "panel-title" }, [
          el("span", { text: "Live PII Redaction Sandbox" }),
          el("button", { type: "button", class: "btn btn-primary btn-sm", text: "Redact PII", onClick: runPiiTest }),
        ]),
        piiInput,
        piiOutput,
      ]),
    ]),
    el("div", { class: "panel" }, [
      el("div", { class: "panel-title" }, [
        el("span", { text: "Tamper-Evident SHA-256 Hash-Chained Audit Ledger" }),
        el("div", { class: "row" }, [
          el("button", { type: "button", class: "btn btn-ok btn-sm", text: "Verify Chain Integrity", onClick: verifyChain }),
          el("button", { type: "button", class: "btn btn-sm", text: "Refresh", onClick: loadAudit }),
        ]),
      ]),
      verifyResultBox,
      auditHost,
    ])
  );

  await loadAudit();
  await runPiiTest();
  return null;
}

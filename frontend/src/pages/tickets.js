import { apiFetch } from "/static/js/api.js";

export async function renderTicketsView(container, ctx) {
  const { el, showToast, openDialog, closeDialog, refreshTicketBadge, user } = ctx;
  const canEdit = ["agent", "supervisor", "admin"].includes(user.role);
  let statusFilter = "";
  let sevFilter = "";

  const tableHost = el("div", { class: "table-wrap" });

  function sevBadge(sev) {
    const cls = sev === "P1" ? "badge-danger" : sev === "P2" ? "badge-warn" : sev === "P3" ? "badge-accent" : "badge-neutral";
    return el("span", { class: `badge ${cls}`, text: sev });
  }

  function statusBadge(st) {
    const cls = st === "resolved" ? "badge-ok" : st === "escalated" ? "badge-danger" : st === "in_progress" ? "badge-accent" : "badge-warn";
    return el("span", { class: `badge ${cls}`, text: st.replace("_", " ") });
  }

  async function loadTickets() {
    const params = new URLSearchParams();
    if (statusFilter) params.set("status", statusFilter);
    if (sevFilter) params.set("severity", sevFilter);
    const data = await apiFetch(`/api/v1/tickets${params.toString() ? "?" + params : ""}`);
    const rows = data.tickets || [];

    const body = el("tbody", {}, rows.map((tk) =>
      el("tr", {}, [
        el("td", { class: "mono", text: tk.ticket_id }),
        el("td", {}, [el("strong", { text: tk.title }), el("div", { class: "muted", text: `${tk.category} · ${tk.caller_email}` })]),
        el("td", {}, [sevBadge(tk.severity)]),
        el("td", {}, [statusBadge(tk.status)]),
        el("td", { class: "mono", text: tk.assigned_queue }),
        el("td", {}, [
          el("div", { class: "row", style: "gap:6px" }, [
            el("button", {
              type: "button",
              class: "btn btn-sm",
              text: "Inspect",
              onClick: () => openTicketModal(tk),
            }),
            canEdit && tk.status !== "resolved"
              ? el("button", {
                  type: "button",
                  class: "btn btn-ok btn-sm",
                  text: "Resolve",
                  onClick: async () => {
                    await apiFetch(`/api/v1/tickets/${tk.ticket_id}`, { method: "PATCH", body: { status: "resolved" } });
                    showToast(`${tk.ticket_id} marked resolved`, "ok");
                    refreshTicketBadge();
                    loadTickets();
                  },
                })
              : null,
          ]),
        ]),
      ])
    ));

    tableHost.replaceChildren(
      rows.length
        ? el("table", {}, [
            el("thead", {}, [el("tr", {}, ["ID", "Incident", "Severity", "Status", "Queue", "Actions"].map((h) => el("th", { text: h })))]),
            body,
          ])
        : el("p", { class: "muted", text: "No incident tickets match the current filter for this tenant." })
    );
    refreshTicketBadge();
  }

  function openTicketModal(tk) {
    openDialog(`Ticket ${tk.ticket_id}`, el("div", { class: "stack-md" }, [
      el("div", { class: "row" }, [sevBadge(tk.severity), statusBadge(tk.status), el("span", { class: "badge badge-neutral", text: tk.assigned_queue })]),
      el("div", {}, [el("div", { class: "micro-label", text: "Title" }), el("strong", { text: tk.title })]),
      el("div", {}, [el("div", { class: "micro-label", text: "Description" }), el("p", { text: tk.description })]),
      el("div", {}, [
        el("div", { class: "micro-label", text: "Worker-Drafted RCA & SLA Guidance" }),
        el("pre", { class: "citation-card mono", style: "white-space:pre-wrap;margin-top:6px", text: tk.rca_draft || "Pending async worker drafting…" }),
      ]),
      el("div", {}, [
        el("div", { class: "micro-label", text: "KB References & Warm-Transfer Packet" }),
        el("pre", { class: "citation-card mono", style: "white-space:pre-wrap;margin-top:6px", text: JSON.stringify({ kb_refs: tk.kb_refs, handoff_packet: tk.handoff_packet }, null, 2) }),
      ]),
    ]));
  }

  function openCreateModal() {
    const titleEl = el("input", { type: "text", required: true, placeholder: "Brief incident summary" });
    const descEl = el("textarea", { required: true, placeholder: "Symptoms, error codes, impacted users" });
    const sevEl = el("select", {}, ["P1", "P2", "P3", "P4"].map((s) => el("option", { value: s, selected: s === "P2", text: s })));
    const catEl = el("select", {}, ["shipping", "returns", "billing", "orders", "fraud", "escalation", "support"].map((c) => el("option", { value: c, text: c })));

    const form = el("form", {
      class: "stack-md",
      onSubmit: async (e) => {
        e.preventDefault();
        try {
          await apiFetch("/api/v1/tickets", {
            method: "POST",
            body: { title: titleEl.value, description: descEl.value, severity: sevEl.value, category: catEl.value },
          });
          closeDialog();
          showToast("Ticket created & queued for async RCA draft", "ok");
          loadTickets();
        } catch (err) {
          showToast(err.message, "danger");
        }
      },
    }, [
      el("label", { class: "field" }, [el("span", { text: "Title" }), titleEl]),
      el("div", { class: "grid-2" }, [
        el("label", { class: "field" }, [el("span", { text: "Severity" }), sevEl]),
        el("label", { class: "field" }, [el("span", { text: "Category" }), catEl]),
      ]),
      el("label", { class: "field" }, [el("span", { text: "Description" }), descEl]),
      el("button", { type: "submit", class: "btn btn-primary", text: "Create Incident Ticket" }),
    ]);
    openDialog("Create Incident Ticket", form);
  }

  const toolbar = el("div", { class: "row-between" }, [
    el("div", { class: "row" }, [
      el("select", {
        style: "width:auto",
        onChange: (e) => { statusFilter = e.target.value; loadTickets(); },
      }, [
        el("option", { value: "", text: "All Statuses" }),
        el("option", { value: "open", text: "Open" }),
        el("option", { value: "in_progress", text: "In Progress" }),
        el("option", { value: "escalated", text: "Escalated" }),
        el("option", { value: "resolved", text: "Resolved" }),
      ]),
      el("select", {
        style: "width:auto",
        onChange: (e) => { sevFilter = e.target.value; loadTickets(); },
      }, [
        el("option", { value: "", text: "All Severities" }),
        el("option", { value: "P1", text: "P1 Critical" }),
        el("option", { value: "P2", text: "P2 High" }),
        el("option", { value: "P3", text: "P3 Medium" }),
        el("option", { value: "P4", text: "P4 Low" }),
      ]),
    ]),
    el("div", { class: "row" }, [
      el("button", { type: "button", class: "btn btn-sm", text: "Refresh", onClick: loadTickets }),
      canEdit ? el("button", { type: "button", class: "btn btn-primary btn-sm", text: "+ New Ticket", onClick: openCreateModal }) : null,
    ]),
  ]);

  container.append(el("div", { class: "panel" }, [toolbar, tableHost]));
  await loadTickets();
  return null;
}

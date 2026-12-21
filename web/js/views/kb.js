import { apiFetch, getToken } from "/static/js/api.js";

export async function renderKBView(container, ctx) {
  const { el, showToast, openDialog, closeDialog, user } = ctx;
  const canIngest = ["supervisor", "admin"].includes(user.role);

  const searchInput = el("input", { type: "text", placeholder: "Try: AADSTS50076, blue screen, 502 gateway, or expiring wifi cert…" });
  const resultsBox = el("div", { class: "stack-sm" });
  const catalogBox = el("div", { class: "grid-2" });

  async function runSearch(query) {
    if (!query.trim()) return;
    const data = await apiFetch("/api/v1/kb/search", { method: "POST", body: { query, top_k: 5 } });
    resultsBox.replaceChildren(
      el("div", { class: "row-between" }, [
        el("span", { class: "micro-label", text: data.algorithm }),
        el("span", { class: "badge badge-ok", text: `${data.latency_ms} ms` }),
      ])
    );
    if (!data.hits?.length) {
      resultsBox.append(el("p", { class: "muted", text: "No matching runbook chunks found." }));
      return;
    }
    for (const h of data.hits) {
      resultsBox.append(
        el("div", { class: "citation-card" }, [
          el("div", { class: "row-between" }, [
            el("strong", { text: `${h.title} · § ${h.section}` }),
            el("span", { class: "badge badge-accent", text: `RRF ${h.rrf_score}` }),
          ]),
          el("div", { text: h.snippet }),
          el("div", { class: "score-row" }, [
            el("span", { text: `BM25: ${h.bm25_score}` }),
            el("span", { text: `TF-IDF Cosine: ${h.tfidf_score}` }),
            el("span", { text: `doc_id: ${h.doc_id}` }),
          ]),
        ])
      );
    }
  }

  async function loadCatalog() {
    const data = await apiFetch("/api/v1/kb");
    catalogBox.replaceChildren(
      ...(data.documents || []).map((d) =>
        el("div", { class: "citation-card" }, [
          el("div", { class: "row-between" }, [
            el("strong", { text: d.title }),
            el("span", { class: "badge badge-neutral", text: d.category }),
          ]),
          el("div", { class: "muted mono", text: `${d.doc_id} · ${d.tenant_scope}` }),
          el("div", { class: "row", style: "gap:4px" }, (d.tags || []).slice(0, 6).map((t) => el("span", { class: "badge badge-accent", text: t }))),
          el("button", {
            type: "button",
            class: "btn btn-sm",
            style: "align-self:flex-start",
            text: "Read Runbook",
            onClick: () => openDialog(d.title, el("pre", { class: "mono", style: "white-space:pre-wrap;font-size:12.5px", text: d.content })),
          }),
        ])
      )
    );
  }

  function openIngestModal() {
    const idEl = el("input", { type: "text", required: true, placeholder: "e.g. zoom-room-reset" });
    const titleEl = el("input", { type: "text", required: true, placeholder: "Zoom Room Audio Reset Runbook" });
    const catEl = el("input", { type: "text", value: "collaboration" });
    const tagsEl = el("input", { type: "text", placeholder: "zoom, audio, conference, hdmi" });
    const contentEl = el("textarea", { required: true, style: "min-height:140px", placeholder: "## Symptoms\n...\n## Resolution Steps\n..." });

    const form = el("form", {
      class: "stack-md",
      onSubmit: async (e) => {
        e.preventDefault();
        try {
          await apiFetch("/api/v1/kb", {
            method: "POST",
            body: {
              doc_id: idEl.value.trim(),
              title: titleEl.value.trim(),
              category: catEl.value.trim(),
              tags: tagsEl.value.split(",").map((s) => s.trim()).filter(Boolean),
              content: contentEl.value.trim(),
            },
          });
          closeDialog();
          showToast("Runbook live-indexed into Hybrid RAG!", "ok");
          loadCatalog();
        } catch (err) {
          showToast(err.message, "danger");
        }
      },
    }, [
      el("div", { class: "grid-2" }, [
        el("label", { class: "field" }, [el("span", { text: "Doc ID (slug)" }), idEl]),
        el("label", { class: "field" }, [el("span", { text: "Category" }), catEl]),
      ]),
      el("label", { class: "field" }, [el("span", { text: "Title" }), titleEl]),
      el("label", { class: "field" }, [el("span", { text: "Tags (comma-separated)" }), tagsEl]),
      el("label", { class: "field" }, [el("span", { text: "Markdown Content" }), contentEl]),
      el("button", { type: "submit", class: "btn btn-primary", text: "Publish & Index Live" }),
    ]);
    openDialog("Ingest New IT Runbook", form);
  }

  function openUploadModal() {
    const fileEl = el("input", { type: "file", accept: ".pdf,.docx,.md,.txt", required: true });
    const catEl = el("input", { type: "text", value: "policy" });
    const tagsEl = el("input", { type: "text", placeholder: "refund, warranty, shipping" });
    const form = el("form", {
      class: "stack-md",
      onSubmit: async (e) => {
        e.preventDefault();
        if (!fileEl.files?.[0]) return;
        const fd = new FormData();
        fd.append("file", fileEl.files[0]);
        fd.append("category", catEl.value.trim() || "policy");
        fd.append("tags", tagsEl.value.trim());
        try {
          const resp = await fetch("/api/v1/kb/upload", {
            method: "POST",
            headers: { Authorization: `Bearer ${getToken()}` },
            body: fd,
          });
          const data = await resp.json();
          if (!resp.ok) throw new Error(data?.error?.message || "Upload failed");
          closeDialog();
          showToast(`Indexed ${data.filename} (${data.chars_extracted} chars)!`, "ok");
          loadCatalog();
        } catch (err) {
          showToast(err.message, "danger");
        }
      },
    }, [
      el("label", { class: "field" }, [el("span", { text: "Document (.pdf, .docx, .md, .txt)" }), fileEl]),
      el("div", { class: "grid-2" }, [
        el("label", { class: "field" }, [el("span", { text: "Category" }), catEl]),
        el("label", { class: "field" }, [el("span", { text: "Tags" }), tagsEl]),
      ]),
      el("button", { type: "submit", class: "btn btn-primary", text: "Extract, Chunk & Index" }),
    ]);
    openDialog("Upload PDF / DOCX Policy", form);
  }

  container.append(
    el("div", { class: "panel" }, [
      el("div", { class: "panel-title" }, [
        el("span", { text: "Hybrid RAG Score Inspector" }),
        canIngest ? el("div", { class: "row" }, [
          el("button", { type: "button", class: "btn btn-ok btn-sm", text: "Upload PDF/DOCX", onClick: openUploadModal }),
          el("button", { type: "button", class: "btn btn-primary btn-sm", text: "+ Paste Policy", onClick: openIngestModal }),
        ]) : null,
      ]),
      el("form", {
        class: "row",
        style: "flex-wrap:nowrap",
        onSubmit: (e) => { e.preventDefault(); runSearch(searchInput.value); },
      }, [el("div", { style: "flex:1" }, [searchInput]), el("button", { type: "submit", class: "btn btn-ok", text: "Search" })]),
      resultsBox,
    ]),
    el("div", { class: "panel" }, [
      el("div", { class: "panel-title", text: "Indexed Enterprise Runbooks" }),
      catalogBox,
    ])
  );

  await loadCatalog();
  searchInput.value = "change delivery address laptop order shipped";
  await runSearch(searchInput.value);
  return null;
}

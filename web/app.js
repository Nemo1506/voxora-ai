import { apiFetch, clearAuth, getStoredUser, getToken, saveAuth } from "/static/js/api.js";
import { renderStudioView } from "/static/js/views/studio.js";
import { renderOrdersView } from "/static/js/views/orders.js";
import { renderTicketsView } from "/static/js/views/tickets.js";
import { renderKBView } from "/static/js/views/kb.js";
import { renderDistributedView } from "/static/js/views/distributed.js";
import { renderSecurityView } from "/static/js/views/security.js";

const VIEW_META = {
  studio: ["Live Voice Studio", "VAD → STT → Intent → Customer Auth Gate → Policy & Order Tools → Clause-Streamed TTS"],
  orders: ["Orders & Call Analytics", "Live e-commerce orders, shipping addresses & worker-generated post-call analytics reports"],
  tickets: ["Escalations & Queue", "Carrier intercepts, warm-transfer packets, billing disputes & SLA tracking"],
  kb: ["Store Policies & Hybrid RAG", "Okapi BM25 + Sublinear TF-IDF Cosine fused via Reciprocal Rank Fusion (RRF k=60)"],
  distributed: ["Distributed Systems & Telemetry", "Circuit breakers, provider failover, durable event bus, DLQ replay & OpenTelemetry spans"],
  security: ["Security, Compliance & Audit", "Tamper-evident SHA-256 hash-chained audit ledger, PII redaction & multi-tenant RBAC"],
};

const appState = { user: null, activeView: "studio", cleanup: null };

export function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "text") node.textContent = String(v);
    else node.setAttribute(k, v === true ? "" : String(v));
  }
  for (const child of Array.isArray(children) ? children : [children]) {
    if (child === null || child === undefined || child === false) continue;
    node.append(typeof child === "string" || typeof child === "number" ? document.createTextNode(String(child)) : child);
  }
  return node;
}

export function showToast(message, kind = "info") {
  const region = document.getElementById("toast-region");
  const node = el("div", { class: `toast ${kind === "ok" ? "toast-ok" : kind === "danger" ? "toast-danger" : ""}`, text: message });
  region.append(node);
  setTimeout(() => node.remove(), 3800);
}

export function openDialog(title, contentNode) {
  const dlg = document.getElementById("app-dialog");
  document.getElementById("dialog-title").textContent = title;
  document.getElementById("dialog-body").replaceChildren(contentNode);
  if (typeof dlg.showModal === "function") dlg.showModal();
  else dlg.setAttribute("open", "");
}

export function closeDialog() {
  const dlg = document.getElementById("app-dialog");
  if (typeof dlg.close === "function") dlg.close();
  else dlg.removeAttribute("open");
}

export function setWsBadge(label, mode = "neutral") {
  const pill = document.getElementById("ws-pill");
  if (!pill) return;
  pill.textContent = label;
  pill.className = `status-pill status-${mode}`;
}

export async function refreshTicketBadge() {
  try {
    const data = await apiFetch("/api/v1/tickets");
    const openCount = (data.tickets || []).filter((t) => t.status !== "resolved").length;
    document.getElementById("nav-ticket-count").textContent = String(openCount);
  } catch {}
}

async function navigate(view) {
  if (appState.cleanup) { appState.cleanup(); appState.cleanup = null; }
  appState.activeView = view;
  const [title, subtitle] = VIEW_META[view] || VIEW_META.studio;
  document.getElementById("view-title").textContent = title;
  document.getElementById("view-subtitle").textContent = subtitle;
  document.querySelectorAll(".nav-item").forEach((btn) => btn.classList.toggle("active", btn.dataset.view === view));

  const container = document.getElementById("view-container");
  container.replaceChildren();
  const ctx = { user: appState.user, el, showToast, openDialog, closeDialog, setWsBadge, refreshTicketBadge };

  if (view === "studio") appState.cleanup = await renderStudioView(container, ctx);
  else if (view === "orders") appState.cleanup = await renderOrdersView(container, ctx);
  else if (view === "tickets") appState.cleanup = await renderTicketsView(container, ctx);
  else if (view === "kb") appState.cleanup = await renderKBView(container, ctx);
  else if (view === "distributed") appState.cleanup = await renderDistributedView(container, ctx);
  else if (view === "security") appState.cleanup = await renderSecurityView(container, ctx);
}

function showApp(user) {
  appState.user = user;
  document.getElementById("login-view").hidden = true;
  document.getElementById("app-shell").hidden = false;
  document.getElementById("sidebar-tenant").textContent = user.tenant_name;
  document.getElementById("sidebar-user").textContent = user.full_name.split(" (")[0];
  document.getElementById("sidebar-role").textContent = user.role;
  refreshTicketBadge();
  navigate(appState.activeView);
}

function showLogin() {
  if (appState.cleanup) { appState.cleanup(); appState.cleanup = null; }
  document.getElementById("app-shell").hidden = true;
  document.getElementById("login-view").hidden = false;
  setWsBadge("Call Idle", "neutral");
}

async function doLogin(email, password) {
  const errEl = document.getElementById("login-error");
  errEl.hidden = true;
  try {
    const res = await apiFetch("/api/v1/auth/login", { method: "POST", body: { email, password } });
    saveAuth(res.access_token, res.user);
    showToast(`Signed in to ${res.user.tenant_name}`, "ok");
    showApp(res.user);
  } catch (err) {
    errEl.textContent = err.message;
    errEl.hidden = false;
  }
}

document.getElementById("login-form").addEventListener("submit", (e) => {
  e.preventDefault();
  doLogin(document.getElementById("login-email").value.trim(), document.getElementById("login-password").value);
});

document.querySelectorAll(".pill-btn[data-email]").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.getElementById("login-email").value = btn.dataset.email;
    document.getElementById("login-password").value = btn.dataset.pass;
    doLogin(btn.dataset.email, btn.dataset.pass);
  });
});

document.querySelectorAll("#main-nav .nav-item").forEach((btn) => {
  btn.addEventListener("click", () => navigate(btn.dataset.view));
});

document.getElementById("dialog-close").addEventListener("click", closeDialog);
document.getElementById("app-dialog").addEventListener("click", (e) => { if (e.target.id === "app-dialog") closeDialog(); });
document.getElementById("theme-toggle").addEventListener("click", () => {
  const root = document.documentElement;
  const next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
  root.setAttribute("data-theme", next);
  localStorage.setItem("voxora_theme", next);
});
document.getElementById("logout-btn").addEventListener("click", () => { clearAuth(); showLogin(); });

const savedTheme = localStorage.getItem("voxora_theme");
if (savedTheme) document.documentElement.setAttribute("data-theme", savedTheme);

(async () => {
  if (getToken()) {
    try { const me = await apiFetch("/api/v1/auth/me"); showApp(me); return; }
    catch { clearAuth(); }
  }
  const cached = getStoredUser();
  if (cached?.email) document.getElementById("login-email").value = cached.email;
  showLogin();
})();

# Voxora AI — Enterprise Autonomous Voice Intelligence Platform

> **An actual software product, not a college notebook or Streamlit wrapper.**  
> Multi-tenant, full-duplex Voice AI platform for **E-Commerce Customer Support** — featuring real-time voice streaming (`VAD → STT → Intent → Customer Auth Gate → Hybrid RAG → Order Policy & Tools → Clause-Streamed TTS`), epoch-based barge-in cancellation, distributed async workers generating post-call analytics reports, provider circuit breakers with automatic failover, tamper-evident SHA-256 hash-chained auditing, and an enterprise observability web console.

---

## The 9-Step Autonomous Call Flow

Example caller utterance: *"I ordered a laptop three days ago. Where is my order? And I want to change the delivery address."*

1. **Understands the customer's voice** via Web Audio API PCM16 streaming + adaptive VAD (`vad.py`).
2. **Converts speech into text** via swappable `STTEngine` (`FasterWhisperAdapter` INT8 local or `MockSTTAdapter`).
3. **Identifies the customer's intent** (`order_tracking_and_address_change`, `return_or_refund`, `order_cancellation`, `billing_inquiry`, `human_escalation`).
4. **Authenticates the customer** before accessing any order data (`authenticate_customer` with email + 4-digit PIN / phone last-4; unauthenticated tool calls are **hard-blocked by `ToolRegistry`**).
5. **Retrieves live order details** & carrier timeline checkpoints from SQLite (`get_customer_orders`).
6. **Checks address-change eligibility** against fulfillment policy (`processing`/`packed` → allowed free; `shipped`/`out_for_delivery` → blocked, carrier intercept required).
7. **Executes authorized operation or escalates** (`update_delivery_address` logged with SHA-256 audit hash, or `escalate_to_human_agent` with warm-transfer packet to `logistics-tier2`).
8. **Responds naturally using generated speech** (clause-streamed `EdgeTTSAdapter` neural MP3 or offline WAV synth, interruptible via epoch barge-in).
9. **Saves conversation & generates analytics report** asynchronously via `AsyncWorker` → `analytics_reports` (intent, auth status, containment rate, QA score, predicted CSAT, sentiment, avg E2E latency).

---

## Quickstart (Runs Immediately, Zero API Keys Required)

```bash
python -m pip install -r requirements.txt
python run.py
```

Open **`http://127.0.0.1:8080`** and click any quick demo login pill:

| Role | Store Tenant | Email | Password |
|---|---|---|---|
| **Admin** | NovaMart Retail | `admin@novamart.com` | `Admin@Voxora!` |
| **Support Lead** | NovaMart Retail | `lead@novamart.com` | `Lead@Voxora!` |
| **Voice Agent** | NovaMart Retail | `agent@novamart.com` | `Agent@Voxora!` |
| **QA Auditor** | NovaMart Retail | `audit@novamart.com` | `Audit@Voxora!` |
| **Admin** | VeloxGear Store | `ops@veloxgear.com` | `Ops@Voxora!` |

### Demo Customer Accounts (For Live Call Authentication)

| Customer | Email | PIN / Phone Last-4 | Order | Policy Outcome |
|---|---|---|---|---|
| **Maya Sharma** | `maya.sharma@gmail.com` | `4821` / `7319` | `ORD-88421` (NovaBook Pro 14, `processing`) | Address change **ALLOWED** |
| **Rohan Kapoor** | `rohan.kapoor@gmail.com` | `9104` / `5520` | `ORD-88109` (AeroSlim 15, `shipped`) | **BLOCKED → Escalated** to `logistics-tier2` |
| **Alex Rivera** | `alex.rivera@gmail.com` | `3340` / `8844` | `ORD-87950` (UltraView 4K Monitor, `delivered`) | Return/refund **ELIGIBLE** |

### Multi-Process Distributed Mode

```bash
# Terminal 1 — Real-time Voice API Gateway
python run.py --mode api --port 8080

# Terminal 2 — Standalone Async Worker (analytics reports, QA, RCA, webhooks)
python run.py --mode worker
```

### Enable Gemini 4 Hydrogen (Optional)

```powershell
$env:GEMINI_API_KEY="your-key-here"
$env:VOXORA_LLM_PROVIDER="gemini"
python run.py
```

---

## Tests, Evaluations & Benchmarks

```bash
python -m unittest discover -s tests -v
python evals/run_evals.py --strict
python benchmarks/load_test.py
```

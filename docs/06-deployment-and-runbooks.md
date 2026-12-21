# Deployment & Operations Runbooks — Voxora AI

## 1. Local Quickstart (One Command, Zero External Dependencies)

```bash
python -m pip install -r requirements.txt
python run.py
```

Open `http://127.0.0.1:8080` in Chrome or Edge.
Default demo credentials (seeded automatically on first launch):
- **Admin (`novamart`):** `admin@novamart.com` / `Admin@Voxora!` (or click quick demo sign-in pills on login)
- **Supervisor (`novamart`):** `lead@novamart.com` / `Lead@Voxora!`
- **Agent (`novamart`):** `agent@novamart.com` / `Agent@Voxora!`
- **Admin (`veloxgear`):** `ops@veloxgear.com` / `Ops@Voxora!`

---

## 2. Multi-Process Distributed Mode (Recommended for Live Architecture Demo)

Run the API gateway and background worker as separate OS processes communicating via the durable EventBus:

```bash
# Terminal 1 — Real-time Voice API Gateway
python run.py --mode api --port 8080

# Terminal 2 — Async Worker Process (QA, SLA, RCA, Webhooks, Rollups)
python run.py --mode worker
```

---

## 3. Optional Cloud Provider Configuration

Copy `.env.example` to `.env`:
- **Gemini 4 Hydrogen LLM:** Set `GEMINI_API_KEY=...` and `AEGIS_LLM_PROVIDER=gemini`
- **OpenAI-compatible (Ollama/vLLM/OpenAI/Groq):** Set `OPENAI_COMPAT_BASE_URL`, `OPENAI_COMPAT_API_KEY`, `OPENAI_COMPAT_MODEL`, and `AEGIS_LLM_PROVIDER=openai_compat`
- **Local Whisper STT:** Set `AEGIS_STT_PROVIDER=whisper` and `AEGIS_WHISPER_MODEL=tiny.en`
- **Redis Streams EventBus:** Set `EVENT_BUS_BACKEND=redis` and `REDIS_URL=redis://localhost:6379/0`

---

## 4. Docker Compose & Kubernetes

```bash
# Full stack: API, Worker, Redis, Prometheus
docker compose -f deploy/docker-compose.yml up --build

# Kubernetes deployment
kubectl apply -f deploy/k8s/
```

---

## 5. SRE Runbooks

### Runbook A: Provider Circuit Breaker Stuck `OPEN`
1. Open **Distributed Systems** view in Console (or call `GET /api/v1/distributed/state`).
2. Check upstream error rate in logs by filtering `stage=llm` (or `stt` / `tts`).
3. Confirm fallback adapter is serving requests (`fallback_used=true`).
4. Once upstream recovers, wait for `recovery_timeout_s` (default 20 s) for `HALF_OPEN` probe, or trigger `POST /api/v1/distributed/breakers/{stage}/reset`.

### Runbook B: Dead-Letter Queue (DLQ) Backlog Growing
1. Inspect failed event payloads in **Distributed Systems → DLQ**.
2. Verify downstream webhook endpoint / DB connectivity.
3. Replay resolved events with `POST /api/v1/distributed/dlq/replay`.

### Runbook C: Audit Hash Chain Integrity Failure
1. Run `GET /api/v1/audit/verify`.
2. Record `broken_at_id` and isolate database write credentials immediately.
3. Restore from last verified immutable backup and open a P1 Security Incident ticket.

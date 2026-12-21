# Voxora AI — Backend Microservices Structure

Each service runs as an **independent FastAPI application** (reusing shared domain/infra code in `src/voxora/` so there is zero duplicated business logic).

| Service | Port | Entrypoint | Responsibility |
|---|---|---|---|
| **API Gateway** | `8080` | `services/api_gateway/app.py` | Routes requests and validates access |
| **Auth Service** | `8001` | `services/auth_service/app.py` | Login, JWT and permissions |
| **Voice Service** | `8002` | `services/voice_service/app.py` | Audio streaming and transcription |
| **AI Orchestrator** | `8003` | `services/ai_orchestrator/app.py` | LangGraph workflows (6 specialized agents) |
| **RAG Service** | `8004` | `services/rag_service/app.py` | Document ingestion (PDF/DOCX/MD) and retrieval |
| **Customer Service** | `8005` | `services/customer_service/app.py` | Customer information & identity verification |
| **Order Service** | `8006` | `services/order_service/app.py` | Order lookup, policy checks & updates |
| **Analytics Service** | `8007` | `services/analytics_service/app.py` | Conversation analysis, CSAT & cost reports |
| **Notification Service** | `8008` | `services/notification_service/app.py` | Email, SMS & escalation notification events |

## Running Individually

```bash
PYTHONPATH=src python -m uvicorn services.auth_service.app:app --port 8001
PYTHONPATH=src python -m uvicorn services.order_service.app:app --port 8006
# ...or launch the unified dev gateway on port 8080:
python run.py
```

## Running All 9 Microservices Together

```bash
python run_microservices.py
```

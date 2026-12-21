# Voxora AI — Enterprise System Architecture

This document maps **1:1** to the target production architecture for Voxora AI.

```mermaid
flowchart TB
    Customer["CUSTOMER"] --> WebUI["Web Voice Interface (web/)"]
    WebUI --> LiveKit["WebRTC / LiveKit (livekit_adapter.py | WS PCM16 fallback)"]
    LiveKit --> Gateway["API Gateway (FastAPI / api/main.py)"]
    Gateway --> VPS["Voice Processing Service (voice/pipeline.py + vad.py)"]
    VPS --> STT["Speech-to-Text (Faster-Whisper INT8 | Mock)"]
    STT --> Transcript["USER TRANSCRIPT"]
    Transcript --> Orch["AI Orchestrator — LangGraph StateGraph (orchestrator/graph.py)"]

    subgraph Agents["Parallel Specialized Agents"]
        Intent["Intent Agent"]
        Context["Context Agent"]
        Security["Security Agent"]
    end

    Orch --> Intent
    Orch --> Context
    Orch --> Security
    Intent --> RAG["RAG Engine (rag/hybrid_retriever.py)"]
    Context --> RAG
    Security --> RAG

    RAG --> Qdrant["Vector Database — Qdrant (infra/qdrant_store.py)"]
    Qdrant --> LLM["LLM Engine (Gemini 4 Hydrogen | OpenAI-Compat | Voxora Agent)"]
    LLM --> Tools["TOOL EXECUTION (tools/registry.py + ecommerce_tools.py)"]

    subgraph Domain["Domain Services (src/voxora/services/)"]
        OrderSvc["Order Service"]
        CustSvc["Customer Service"]
        SuppSvc["Support Service"]
    end

    Tools --> OrderSvc
    Tools --> CustSvc
    Tools --> SuppSvc

    OrderSvc --> RespText["RESPONSE TEXT"]
    CustSvc --> RespText
    SuppSvc --> RespText
    RespText --> TTS["Text-to-Speech (Edge-TTS | WAV Synth)"]
    TTS --> VoiceOut["CUSTOMER VOICE"]

    subgraph Events["Event-Driven Infrastructure"]
        Kafka["Apache Kafka (infra/kafka_bus.py)"]
        W1["Analytics Worker"]
        W2["Notification Worker"]
        W3["Logging Worker"]
        Redis["Redis — Session Cache (infra/redis_cache.py)"]
        PG["PostgreSQL — Persistent Data (storage/database.py)"]
    end

    VPS -.->|"Publish topics"| Kafka
    Kafka --> W1
    Kafka --> W2
    Kafka --> W3
    Context <--> Redis
    OrderSvc <--> PG
    CustSvc <--> PG
    SuppSvc <--> PG
```

## Component-to-Code Mapping

| Architecture Layer | Source Module | Local Runtime Mode | Cloud / Docker Mode |
|---|---|---|---|
| **Web Voice Interface** | `web/index.html`, `web/js/` | Zero-build ES Modules + Web Audio | Same (served via Ingress/CDN) |
| **WebRTC / LiveKit** | `src/voxora/infra/livekit_adapter.py` | Full-duplex WS PCM16 + JWT mint | LiveKit Server (`LIVEKIT_URL`) |
| **API Gateway** | `src/voxora/api/main.py` | FastAPI + Uvicorn | Stateless K8s HPA pods |
| **Voice Processing Service** | `src/voxora/voice/pipeline.py`, `vad.py` | Adaptive VAD + Epoch Barge-in | Dedicated Voice pods |
| **AI Orchestrator (LangGraph)** | `src/voxora/orchestrator/graph.py` | Parallel `StateGraph` DAG | Same + LangGraph tracing |
| **Intent / Context / Security Agents** | `src/voxora/orchestrator/agents.py` | Executed concurrently per turn | Same |
| **RAG Engine / Qdrant** | `src/voxora/infra/qdrant_store.py` | Embedded Hybrid BM25+TF-IDF+RRF | Qdrant Cluster (`QDRANT_URL`) |
| **Order / Customer / Support Services** | `src/voxora/services/*.py` | Risk-tiered Tool Registry | Independent microservices |
| **Apache Kafka** | `src/voxora/infra/kafka_bus.py` | Topic-routed SQLite-WAL broker | Apache Kafka (`KAFKA_BOOTSTRAP_SERVERS`) |
| **Analytics / Notification / Logging Workers** | `src/voxora/distributed/worker.py`, `workers/specialized.py` | Embedded or `--mode worker` | Separate Docker/K8s deployments |
| **Redis Session Cache** | `src/voxora/infra/redis_cache.py` | In-memory TTL cache | Redis (`REDIS_URL`) |
| **PostgreSQL Persistent Data** | `src/voxora/storage/database.py` | SQLite WAL | PostgreSQL (`DATABASE_URL`) |

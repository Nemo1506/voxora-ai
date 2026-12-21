# Database Design & Polyglot Persistence — Voxora AI

Voxora AI intentionally separates storage responsibilities by access pattern:

- **PostgreSQL (`migrations/001_init_postgres.sql`):** Main relational system of record (users, customers, conversations, messages, orders, support_tickets, agent_actions, analytics, audit_log).
- **Qdrant (`src/voxora/infra/qdrant_store.py`):** Dedicated vector database storing policy/PDF/DOCX chunk embeddings (`voxora_policies`).
- **Redis (`src/voxora/infra/redis_cache.py`):** Ephemeral session cache (`voxora:session:{id}` with TTL) and hot-read caching — **never** used as the durable source of truth.

---

## Entity-Relationship Diagram (PostgreSQL)

```mermaid
erDiagram
    users ||--o| customers : "maps to"
    customers ||--o{ conversations : "starts"
    conversations ||--o{ messages : "contains"
    customers ||--o{ orders : "places"
    customers ||--o{ support_tickets : "opens"
    conversations ||--o{ support_tickets : "escalates to"
    conversations ||--o{ agent_actions : "executes"
    conversations ||--|| analytics : "summarized by"

    users {
        uuid id PK
        text name
        text email UK
        text password_hash
        text role
    }
    customers {
        uuid id PK
        uuid user_id FK
        text phone
        text customer_reference UK
    }
    conversations {
        uuid id PK
        uuid customer_id FK
        timestamptz started_at
        timestamptz ended_at
        text status
    }
    messages {
        uuid id PK
        uuid conversation_id FK
        text speaker
        text content
        timestamptz timestamp
    }
    orders {
        uuid id PK
        uuid customer_id FK
        text order_number UK
        text status
        text delivery_address
    }
    support_tickets {
        uuid id PK
        uuid customer_id FK
        text issue
        text priority
        text status
    }
    agent_actions {
        uuid id PK
        uuid conversation_id FK
        text action_type
        jsonb result
    }
    analytics {
        uuid id PK
        uuid conversation_id FK
        text sentiment
        int duration
        text resolution_status
    }
```

---

## Table Responsibilities

| Table | Important Fields | Purpose |
|---|---|---|
| `users` | `id`, `name`, `email`, `password_hash`, `role` | Platform staff & customer auth/RBAC |
| `customers` | `id`, `user_id`, `phone`, `customer_reference` | E-commerce buyer profile & verification factors |
| `conversations` | `id`, `customer_id`, `started_at`, `ended_at`, `status` | Voice/chat session lifecycle |
| `messages` | `id`, `conversation_id`, `speaker`, `content`, `timestamp` | PII-redacted turn transcript & citations |
| `orders` | `id`, `customer_id`, `order_number`, `status`, `delivery_address` | Fulfillment state & editable address |
| `support_tickets` | `id`, `customer_id`, `issue`, `priority`, `status` | Human escalations & warm-transfer packets |
| `agent_actions` | `id`, `conversation_id`, `action_type`, `result` | Structured tool execution log with audit hash |
| `analytics` | `id`, `conversation_id`, `sentiment`, `duration`, `resolution_status` | Worker-generated post-call analytics report |

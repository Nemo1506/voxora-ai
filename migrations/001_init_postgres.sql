-- Voxora AI — Production PostgreSQL 16 Schema Migration (001_init_postgres.sql)
-- Polyglot persistence:
--   PostgreSQL -> Relational system of record (tables below)
--   Qdrant     -> Document embeddings & policy vector search (collection: voxora_policies)
--   Redis      -> Temporary session state & TTL cache (not a replacement for PostgreSQL)

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

CREATE TABLE IF NOT EXISTS users (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       TEXT NOT NULL,
    name            TEXT NOT NULL,
    email           TEXT NOT NULL UNIQUE,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('viewer', 'agent', 'supervisor', 'admin', 'customer')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS customers (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           TEXT NOT NULL,
    user_id             UUID REFERENCES users(id) ON DELETE SET NULL,
    full_name           TEXT NOT NULL,
    email               TEXT NOT NULL,
    phone               TEXT NOT NULL,
    phone_last4         CHAR(4) NOT NULL,
    customer_reference  TEXT NOT NULL UNIQUE,
    verification_pin_hash TEXT NOT NULL,
    loyalty_tier        TEXT NOT NULL DEFAULT 'standard',
    default_address     TEXT NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_customers_tenant_email ON customers(tenant_id, lower(email));

CREATE TABLE IF NOT EXISTS conversations (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           TEXT NOT NULL,
    customer_id         UUID REFERENCES customers(id) ON DELETE SET NULL,
    channel             TEXT NOT NULL DEFAULT 'web-voice',
    primary_intent      TEXT,
    status              TEXT NOT NULL CHECK (status IN ('active', 'completed', 'escalated', 'abandoned')) DEFAULT 'active',
    barge_in_count      INTEGER NOT NULL DEFAULT 0,
    started_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at            TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_conversations_customer ON conversations(customer_id, started_at DESC);

CREATE TABLE IF NOT EXISTS messages (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id     UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    speaker             TEXT NOT NULL CHECK (speaker IN ('customer', 'assistant', 'system')),
    content             TEXT NOT NULL,
    intent              TEXT,
    pii_redacted_count  INTEGER NOT NULL DEFAULT 0,
    citations           JSONB NOT NULL DEFAULT '[]'::jsonb,
    timestamp           TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, timestamp ASC);

CREATE TABLE IF NOT EXISTS orders (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           TEXT NOT NULL,
    customer_id         UUID NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    order_number        TEXT NOT NULL UNIQUE,
    product_name        TEXT NOT NULL,
    category            TEXT NOT NULL,
    amount_usd          NUMERIC(12, 2) NOT NULL CHECK (amount_usd >= 0),
    status              TEXT NOT NULL CHECK (status IN ('processing', 'packed', 'shipped', 'out_for_delivery', 'delivered', 'cancelled', 'return_requested')),
    carrier             TEXT NOT NULL,
    tracking_number     TEXT NOT NULL,
    estimated_delivery  DATE NOT NULL,
    delivery_address    TEXT NOT NULL,
    ordered_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(customer_id, ordered_at DESC);

CREATE TABLE IF NOT EXISTS support_tickets (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           TEXT NOT NULL,
    customer_id         UUID REFERENCES customers(id) ON DELETE SET NULL,
    conversation_id     UUID REFERENCES conversations(id) ON DELETE SET NULL,
    issue               TEXT NOT NULL,
    priority            TEXT NOT NULL CHECK (priority IN ('P1', 'P2', 'P3', 'P4')) DEFAULT 'P3',
    status              TEXT NOT NULL CHECK (status IN ('open', 'in_progress', 'escalated', 'resolved')) DEFAULT 'open',
    assigned_queue      TEXT NOT NULL DEFAULT 'customer-care',
    handoff_packet      JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_support_tickets_status ON support_tickets(tenant_id, status);

CREATE TABLE IF NOT EXISTS agent_actions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id     UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    agent_name          TEXT NOT NULL,
    action_type         TEXT NOT NULL,
    risk_tier           TEXT NOT NULL CHECK (risk_tier IN ('low', 'medium', 'high')) DEFAULT 'low',
    result              JSONB NOT NULL DEFAULT '{}'::jsonb,
    audit_hash          CHAR(64),
    latency_ms          DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    executed_at         TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_agent_actions_conversation ON agent_actions(conversation_id, executed_at ASC);

CREATE TABLE IF NOT EXISTS analytics (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id     UUID NOT NULL UNIQUE REFERENCES conversations(id) ON DELETE CASCADE,
    primary_intent      TEXT NOT NULL DEFAULT 'general_support',
    sentiment           TEXT NOT NULL CHECK (sentiment IN ('positive', 'neutral', 'neutral_concerned', 'frustrated')),
    duration            INTEGER NOT NULL DEFAULT 0,
    resolution_status   TEXT NOT NULL CHECK (resolution_status IN ('resolved_self_service', 'assisted_in_progress', 'escalated_to_human')),
    qa_score            DOUBLE PRECISION NOT NULL,
    csat_prediction     DOUBLE PRECISION NOT NULL,
    total_tokens        INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd  NUMERIC(10, 6) NOT NULL DEFAULT 0.0,
    summary             TEXT NOT NULL DEFAULT '',
    generated_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Event idempotency & tamper-evident audit ledger
CREATE TABLE IF NOT EXISTS processed_events (
    event_id            TEXT PRIMARY KEY,
    consumer_group      TEXT NOT NULL,
    event_type          TEXT NOT NULL,
    processed_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_log (
    seq                 BIGSERIAL PRIMARY KEY,
    audit_id            TEXT NOT NULL UNIQUE,
    tenant_id           TEXT NOT NULL,
    actor               TEXT NOT NULL,
    action              TEXT NOT NULL,
    resource            TEXT NOT NULL,
    risk_tier           TEXT NOT NULL,
    outcome             TEXT NOT NULL,
    details             JSONB NOT NULL DEFAULT '{}'::jsonb,
    prev_hash           CHAR(64) NOT NULL,
    entry_hash          CHAR(64) NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

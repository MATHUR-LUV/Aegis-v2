-- ═══════════════════════════════════════════════════════════
-- AEGIS Database Schema
-- ═══════════════════════════════════════════════════════════

-- Enable fuzzy text matching for incident similarity search
CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS incidents (
    id            VARCHAR(64) PRIMARY KEY,
    description   TEXT        NOT NULL,
    service       VARCHAR(128),
    severity      VARCHAR(32) DEFAULT 'HIGH',
    status        VARCHAR(32) DEFAULT 'OPEN',
    created_at    TIMESTAMPTZ DEFAULT NOW(),
    resolved_at   TIMESTAMPTZ,
    summary       TEXT,
    -- Keywords extracted from description for fast similarity lookup
    keywords      TEXT
);

CREATE TABLE IF NOT EXISTS remediation_history (
    id             SERIAL PRIMARY KEY,
    incident_id    VARCHAR(64) REFERENCES incidents(id),
    attempt_number INT         NOT NULL,
    tool_name      VARCHAR(128),
    tool_args      JSONB,
    thought        TEXT,
    result         JSONB,
    status         VARCHAR(32) DEFAULT 'PENDING',
    created_at     TIMESTAMPTZ DEFAULT NOW(),
    executed_at    TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS approvals (
    id          SERIAL PRIMARY KEY,
    history_id  INT REFERENCES remediation_history(id),
    incident_id VARCHAR(64) REFERENCES incidents(id),
    tool_name   VARCHAR(128),
    tool_args   JSONB,
    thought     TEXT,
    status      VARCHAR(32) DEFAULT 'PENDING',
    created_at  TIMESTAMPTZ DEFAULT NOW(),
    decided_at  TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS service_metrics (
    id           SERIAL PRIMARY KEY,
    service_name VARCHAR(128),
    cpu_pct      FLOAT,
    ram_pct      FLOAT,
    latency_ms   FLOAT,
    error_rate   FLOAT,
    is_healthy   BOOLEAN DEFAULT TRUE,
    recorded_at  TIMESTAMPTZ DEFAULT NOW()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_incidents_status      ON incidents(status);
CREATE INDEX IF NOT EXISTS idx_incidents_service     ON incidents(service);
CREATE INDEX IF NOT EXISTS idx_incidents_description ON incidents USING gin(description gin_trgm_ops);
CREATE INDEX IF NOT EXISTS idx_history_incident_id   ON remediation_history(incident_id);
CREATE INDEX IF NOT EXISTS idx_history_status        ON remediation_history(status);
CREATE INDEX IF NOT EXISTS idx_approvals_status      ON approvals(status);

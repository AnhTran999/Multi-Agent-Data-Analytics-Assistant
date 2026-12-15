-- ============================================================================
-- 03_schema_agent_bi.sql
-- Unified BI Tables for Apache Superset (Layer 1 & Layer 2) & Sub-agent 1 Fast-Path
-- Exactly 2 normalized tables per Unified BI Architecture architecture (Single Source of Truth)
-- ============================================================================

CREATE SCHEMA IF NOT EXISTS agent_bi;

CREATE TABLE agent_bi.agent_daily_metrics_unified (
    id BIGSERIAL PRIMARY KEY,
    report_date DATE NOT NULL,
    service_id VARCHAR(50) NOT NULL,
    section_id VARCHAR(20) NOT NULL,
    dim_type VARCHAR(50) NOT NULL DEFAULT 'OVERALL',
    dim_name VARCHAR(200) NOT NULL DEFAULT 'ALL',
    metric_key VARCHAR(100) NOT NULL,
    metric_value NUMERIC(20,4),
    dod_pct NUMERIC(10,2),
    wow_pct NUMERIC(10,2),
    avg_7d_value NUMERIC(20,4),
    importance_score NUMERIC(5,2) NOT NULL DEFAULT 50.00,
    data_status VARCHAR(20) NOT NULL DEFAULT 'READY',
    extra_json JSONB,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_agent_daily_metrics UNIQUE (
        report_date, service_id, section_id, dim_type, dim_name, metric_key
    )
);

CREATE TABLE agent_bi.agent_alert_logs (
    id BIGSERIAL PRIMARY KEY,
    report_date DATE NOT NULL,
    service_id VARCHAR(50) NOT NULL,
    severity VARCHAR(20) NOT NULL,
    alert_group VARCHAR(50) NOT NULL,
    issue_title VARCHAR(300) NOT NULL,
    hotspot VARCHAR(300),
    metric_value NUMERIC(20,4),
    threshold VARCHAR(100),
    suggested_action TEXT,
    owner_team VARCHAR(100),
    ack_status VARCHAR(20) NOT NULL DEFAULT 'OPEN',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_agent_metrics_svc_date ON agent_bi.agent_daily_metrics_unified(service_id, report_date);
CREATE INDEX idx_agent_alerts_svc_date ON agent_bi.agent_alert_logs(service_id, report_date, severity);

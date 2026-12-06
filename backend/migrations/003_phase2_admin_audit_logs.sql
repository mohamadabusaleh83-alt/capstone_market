-- ============================================================================
-- Capstone Market - Phase 2 Admin Audit Log Additive PostgreSQL Migration
-- ============================================================================
-- Purpose:
--   1. Create persistent audit_logs table for Admin & academic actions if missing.
--   2. Create query indexes for actor, action, target_type, target_id, created_at.
--   3. Preserves all existing production data; performs NO destructive DDL.
--
-- Manual Execution Notes:
--   * Execute after 002_phase2_ai_analysis_and_indexes.sql and after taking a backup.
--   * Run in psql autocommit mode (outside BEGIN/COMMIT) for CONCURRENTLY indexes.
-- ============================================================================

CREATE TABLE IF NOT EXISTS audit_logs (
    id SERIAL PRIMARY KEY,
    actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    actor_name VARCHAR(100),
    actor_email VARCHAR(120),
    actor_role VARCHAR(20),
    action VARCHAR(80) NOT NULL,
    target_type VARCHAR(50) NOT NULL,
    target_id INTEGER,
    target_label VARCHAR(200),
    details_before TEXT,
    details_after TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_audit_logs_actor_id
    ON audit_logs (actor_id);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_audit_logs_action
    ON audit_logs (action);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_audit_logs_target_type
    ON audit_logs (target_type);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_audit_logs_target_id
    ON audit_logs (target_id);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_audit_logs_created_at
    ON audit_logs (created_at);

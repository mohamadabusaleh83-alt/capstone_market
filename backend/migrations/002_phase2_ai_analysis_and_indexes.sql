-- ============================================================================
-- Capstone Market - Phase 2 Idempotent PostgreSQL Migration
-- ============================================================================
-- Purpose:
--   1. Add nullable column projects.ai_analysis (TEXT) if missing.
--   2. Add non-unique relational indexes used by supervisor isolation,
--      application counts, reports, and messages lookups.
--   3. Preserves all existing production data; performs NO destructive DDL.
--
-- Manual Execution Notes:
--   * Execute statements in order against PostgreSQL after taking a backup
--     (e.g., via scripts/migrate_database.py --backup-only).
--   * If running on a busy live production database without brief SHARE locks,
--     run the CREATE INDEX CONCURRENTLY block outside an explicit BEGIN/COMMIT
--     transaction block (e.g., psql autocommit mode).
-- ============================================================================

-- 1. Ensure projects.ai_analysis exists (preserves existing rows as NULL)
ALTER TABLE projects
    ADD COLUMN IF NOT EXISTS ai_analysis TEXT;

-- 2. Phase 2 performance & isolation indexes (use CONCURRENTLY outside tx if live)
CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_notifications_project_id
    ON notifications (project_id);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_projects_supervisor_id
    ON projects (supervisor_id);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_projects_created_by
    ON projects (created_by);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_applications_project_id
    ON applications (project_id);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_applications_student_id
    ON applications (student_id);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_reports_project_id
    ON reports (project_id);

CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_messages_project_id
    ON messages (project_id);

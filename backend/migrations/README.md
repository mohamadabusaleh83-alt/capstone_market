# Capstone Market Database Migration Strategy (Phase 2 Audit)

## Current Framework Status
- The repository does not use Alembic (`backend/init_db.sql` creates only the initial `users` table, and [scripts/migrate_database.py](../../scripts/migrate_database.py) handles dump/restore + sequence synchronization between PostgreSQL hosts).
- At application startup, [backend/main.py](../main.py) runs:
  1. `models.Base.metadata.create_all(bind=engine)` (creates missing tables only; preserves existing tables and rows).
  2. `add_col_if_missing(...)` for additive columns (including `projects.ai_analysis TEXT`).
  3. Idempotent `CREATE INDEX IF NOT EXISTS` statements and `CREATE TABLE IF NOT EXISTS reports (...)`.
- Startup DDL skips destructive operations (`DROP`, `ALTER COLUMN TYPE`, `TRUNCATE`) and uses per-statement rollback/commit isolation so a failed/locked check does not poison the PostgreSQL connection transaction state.

## Manual Production Migration Checklist (Do Not Auto-Run Here)
1. **Take a Backup First:** Run `scripts/migrate_database.py --backup-only` against the target PostgreSQL database before applying changes.
2. **Apply Phase 2 Additive Schemas & Concurrent Indexes:** Run [002_phase2_ai_analysis_and_indexes.sql](002_phase2_ai_analysis_and_indexes.sql) and [003_phase2_admin_audit_logs.sql](003_phase2_admin_audit_logs.sql) in `psql` autocommit mode (outside a `BEGIN`/`COMMIT` transaction) so `CREATE INDEX CONCURRENTLY IF NOT EXISTS` builds indexes without blocking concurrent writes:
   ```bash
   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/002_phase2_ai_analysis_and_indexes.sql
   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/migrations/003_phase2_admin_audit_logs.sql
   ```
3. **Verify:** Check `\d projects` for `ai_analysis` (`text`) and `ix_projects_supervisor_id`, `\d audit_logs` for the audit table, and confirm existing rows remain intact.
4. **Provision Initial Admin Account (When Needed):**
   Use the safe interactive CLI script from `backend/` (no hardcoded credentials or public admin registration):
   ```bash
   python create_admin.py --name "Platform Admin" --email admin@university.edu
   ```
5. **Disabling Startup DDL in Production:** Once [002_phase2_ai_analysis_and_indexes.sql](002_phase2_ai_analysis_and_indexes.sql) and [003_phase2_admin_audit_logs.sql](003_phase2_admin_audit_logs.sql) have been applied on production PostgreSQL, set `ENABLE_STARTUP_DDL=false` in the host environment (keep `true` for local/dev and until migrations are applied). When `ENABLE_STARTUP_DDL=false`, [backend/main.py](../main.py) skips `create_all`, `ALTER TABLE`, and index creation and instead executes a read-only `verify_required_schema(engine)` check that fails fast with a clear `RuntimeError` if required tables or columns (such as `projects.ai_analysis` or `audit_logs`) are missing.
6. **Single-Worker Note:** Render's start command pins `--workers 1` (`uvicorn ... --workers 1`) because rate limiting currently runs in process memory; scaling horizontally (`>1` worker or instance) requires replacing `SlidingWindowLimiter` with a shared backend (Redis or DB counters).

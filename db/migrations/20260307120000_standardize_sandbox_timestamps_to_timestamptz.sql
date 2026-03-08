-- migrate:up
-- Standardize project_sandboxes DateTime columns to timezone-aware (TIMESTAMPTZ)
-- to match ProjectModel and ProjectThreadModel conventions.
-- PostgreSQL will treat existing TIMESTAMP values as UTC when converting to TIMESTAMPTZ.
ALTER TABLE project_sandboxes
  ALTER COLUMN created_at TYPE TIMESTAMPTZ USING created_at AT TIME ZONE 'UTC',
  ALTER COLUMN updated_at TYPE TIMESTAMPTZ USING updated_at AT TIME ZONE 'UTC',
  ALTER COLUMN last_accessed_at TYPE TIMESTAMPTZ USING last_accessed_at AT TIME ZONE 'UTC',
  ALTER COLUMN state_checked_at TYPE TIMESTAMPTZ USING state_checked_at AT TIME ZONE 'UTC',
  ALTER COLUMN last_failure_at TYPE TIMESTAMPTZ USING last_failure_at AT TIME ZONE 'UTC';

-- migrate:down
ALTER TABLE project_sandboxes
  ALTER COLUMN created_at TYPE TIMESTAMP USING created_at AT TIME ZONE 'UTC',
  ALTER COLUMN updated_at TYPE TIMESTAMP USING updated_at AT TIME ZONE 'UTC',
  ALTER COLUMN last_accessed_at TYPE TIMESTAMP USING last_accessed_at AT TIME ZONE 'UTC',
  ALTER COLUMN state_checked_at TYPE TIMESTAMP USING state_checked_at AT TIME ZONE 'UTC',
  ALTER COLUMN last_failure_at TYPE TIMESTAMP USING last_failure_at AT TIME ZONE 'UTC';

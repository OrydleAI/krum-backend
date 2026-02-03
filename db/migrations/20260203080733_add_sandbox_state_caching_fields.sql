-- migrate:up
ALTER TABLE project_sandboxes
ADD COLUMN state_checked_at TIMESTAMP,
ADD COLUMN failure_count INTEGER DEFAULT 0 NOT NULL,
ADD COLUMN last_failure_at TIMESTAMP;

-- Backfill state_checked_at for existing sandboxes
UPDATE project_sandboxes
SET state_checked_at = updated_at
WHERE state_checked_at IS NULL;

-- migrate:down
ALTER TABLE project_sandboxes
DROP COLUMN state_checked_at,
DROP COLUMN failure_count,
DROP COLUMN last_failure_at;

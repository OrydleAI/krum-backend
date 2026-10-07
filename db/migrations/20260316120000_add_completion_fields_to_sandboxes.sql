-- migrate:up

-- Add completion tracking fields to project_sandboxes table
ALTER TABLE project_sandboxes 
ADD COLUMN pr_url TEXT,
ADD COLUMN completion_status TEXT,
ADD COLUMN completed_at TIMESTAMPTZ;

-- Create index for efficient completion status queries
CREATE INDEX idx_project_sandboxes_completion_status_timestamp 
ON project_sandboxes(completion_status, completed_at);

-- migrate:down

-- Remove completion tracking fields
ALTER TABLE project_sandboxes 
DROP COLUMN IF EXISTS completed_at,
DROP COLUMN IF EXISTS completion_status,
DROP COLUMN IF EXISTS pr_url;

-- Drop completion index
DROP INDEX IF EXISTS idx_project_sandboxes_completion_status_timestamp;

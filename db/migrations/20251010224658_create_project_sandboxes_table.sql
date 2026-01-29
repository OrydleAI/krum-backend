-- migrate:up
-- Create project_sandboxes table to store Daytona sandbox metadata
CREATE TABLE project_sandboxes (
  id SERIAL PRIMARY KEY,
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  sandbox_id VARCHAR(255) NOT NULL UNIQUE,
  sandbox_state VARCHAR(50) NOT NULL DEFAULT 'pending',
  daytona_snapshot VARCHAR(255),
  resources JSONB DEFAULT '{"cpu": 2, "memory": 4, "disk": 20}'::jsonb,
  workspace_path VARCHAR(500) DEFAULT '/workspace',
  error_message TEXT,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  last_accessed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  auto_stop_minutes INTEGER DEFAULT 60,
  
  CONSTRAINT unique_project_sandbox UNIQUE(project_id)
);

-- Create indexes for better query performance
CREATE INDEX idx_project_sandboxes_project_id ON project_sandboxes(project_id);
CREATE INDEX idx_project_sandboxes_sandbox_id ON project_sandboxes(sandbox_id);
CREATE INDEX idx_project_sandboxes_state ON project_sandboxes(sandbox_state);

-- Add sandbox_id reference to projects table for quick lookup
ALTER TABLE projects ADD COLUMN sandbox_id VARCHAR(255);
ALTER TABLE projects ADD CONSTRAINT fk_projects_sandbox 
  FOREIGN KEY (sandbox_id) REFERENCES project_sandboxes(sandbox_id);

-- Add comments for documentation
COMMENT ON TABLE project_sandboxes IS 'Stores metadata for Daytona sandboxes associated with projects';
COMMENT ON COLUMN project_sandboxes.sandbox_id IS 'Daytona sandbox identifier from Daytona API';
COMMENT ON COLUMN project_sandboxes.sandbox_state IS 'Current state: pending, starting, running, stopping, stopped, error';
COMMENT ON COLUMN project_sandboxes.resources IS 'Resource allocation: cpu (cores), memory (GiB), disk (GiB)';
COMMENT ON COLUMN project_sandboxes.workspace_path IS 'Working directory path in the sandbox';
COMMENT ON COLUMN project_sandboxes.last_accessed_at IS 'Last time user interacted with sandbox (for auto-stop)';

-- migrate:down
-- Remove foreign key constraint from projects
ALTER TABLE projects DROP CONSTRAINT IF EXISTS fk_projects_sandbox;
ALTER TABLE projects DROP COLUMN IF EXISTS sandbox_id;

-- Drop indexes
DROP INDEX IF EXISTS idx_project_sandboxes_state;
DROP INDEX IF EXISTS idx_project_sandboxes_sandbox_id;
DROP INDEX IF EXISTS idx_project_sandboxes_project_id;

-- Drop the table
DROP TABLE IF EXISTS project_sandboxes;

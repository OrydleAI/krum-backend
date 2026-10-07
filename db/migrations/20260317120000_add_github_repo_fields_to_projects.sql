-- migrate:up

-- Add GitHub repository fields to projects table for automatic repo selection at project creation
ALTER TABLE projects 
ADD COLUMN github_owner VARCHAR(255),
ADD COLUMN github_repo_name VARCHAR(255);

-- Create composite index for efficient lookup by owner and repo
CREATE INDEX idx_projects_github_repo 
ON projects(github_owner, github_repo_name) 
WHERE github_owner IS NOT NULL;

-- migrate:down

-- Remove GitHub repository fields and index
DROP INDEX IF EXISTS idx_projects_github_repo;

ALTER TABLE projects 
DROP COLUMN IF EXISTS github_repo_name,
DROP COLUMN IF EXISTS github_owner;

-- Add updated_at column to track when GitHub installation is reinstalled/updated

-- +goose Up
ALTER TABLE github_installations
ADD COLUMN updated_at TIMESTAMPTZ;

-- Create index on updated_at for efficient sorting
CREATE INDEX idx_github_installations_updated_at ON github_installations(updated_at);

-- +goose Down
DROP INDEX IF EXISTS idx_github_installations_updated_at;
ALTER TABLE github_installations
DROP COLUMN updated_at;

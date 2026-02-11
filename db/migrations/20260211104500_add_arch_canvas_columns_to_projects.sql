-- migrate:up
ALTER TABLE projects
ADD COLUMN arch_canvas_data JSONB NOT NULL DEFAULT '{}'::jsonb,
ADD COLUMN arch_canvas_version INTEGER NOT NULL DEFAULT 0;

-- migrate:down
ALTER TABLE projects
DROP COLUMN IF EXISTS arch_canvas_data,
DROP COLUMN IF EXISTS arch_canvas_version;

-- migrate:up

CREATE TABLE sandbox_files (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id  INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    sandbox_id  INTEGER NOT NULL REFERENCES project_sandboxes(id) ON DELETE CASCADE,
    path        TEXT    NOT NULL,
    file_type   TEXT    NOT NULL DEFAULT 'temporary'
                        CHECK (file_type IN ('temporary', 'persistent')),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    promoted_at TIMESTAMPTZ,

    UNIQUE (sandbox_id, path)
);

CREATE INDEX idx_sandbox_files_sandbox_id ON sandbox_files(sandbox_id);
CREATE INDEX idx_sandbox_files_file_type  ON sandbox_files(file_type);

-- migrate:down

DROP TABLE IF EXISTS sandbox_files;

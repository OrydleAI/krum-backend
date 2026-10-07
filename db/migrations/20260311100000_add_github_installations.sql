-- migrate:up

CREATE TABLE github_installations (
  id SERIAL PRIMARY KEY,
  installation_id BIGINT NOT NULL UNIQUE,
  user_id INTEGER NOT NULL REFERENCES "user"(id) ON DELETE CASCADE,
  org_name TEXT,
  repo_selection TEXT[],
  installed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  revoked_at TIMESTAMPTZ
);

CREATE INDEX idx_github_installations_user_id ON github_installations(user_id);
CREATE INDEX idx_github_installations_revoked_at ON github_installations(revoked_at);

COMMENT ON TABLE github_installations IS 'GitHub App installation metadata per user';

-- migrate:down

DROP INDEX IF EXISTS idx_github_installations_revoked_at;
DROP INDEX IF EXISTS idx_github_installations_user_id;
DROP TABLE IF EXISTS github_installations;

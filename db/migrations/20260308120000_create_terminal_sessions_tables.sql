-- migrate:up
CREATE TABLE terminal_sessions (
  id SERIAL PRIMARY KEY,
  session_id VARCHAR(64) NOT NULL UNIQUE,
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES "user"(id) ON DELETE CASCADE,
  sandbox_id VARCHAR(255) NOT NULL,
  title VARCHAR(255) NOT NULL DEFAULT 'Terminal',
  shell VARCHAR(50) NOT NULL DEFAULT '/bin/bash',
  cwd VARCHAR(500) NOT NULL DEFAULT '/home/krum',
  status VARCHAR(20) NOT NULL DEFAULT 'active',
  exit_code INTEGER,
  cols INTEGER NOT NULL DEFAULT 120,
  rows INTEGER NOT NULL DEFAULT 24,
  started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  last_activity_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  ended_at TIMESTAMPTZ
);

CREATE INDEX idx_terminal_sessions_project_user ON terminal_sessions(project_id, user_id);
CREATE INDEX idx_terminal_sessions_status ON terminal_sessions(status);
CREATE INDEX idx_terminal_sessions_sandbox ON terminal_sessions(sandbox_id);

CREATE TABLE terminal_events (
  id SERIAL PRIMARY KEY,
  session_id VARCHAR(64) NOT NULL REFERENCES terminal_sessions(session_id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  event_type VARCHAR(20) NOT NULL,
  stream VARCHAR(20) NOT NULL DEFAULT 'stdout',
  data TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_terminal_events_session_seq ON terminal_events(session_id, seq);

COMMENT ON TABLE terminal_sessions IS 'Interactive terminal sessions bound to project sandboxes';
COMMENT ON TABLE terminal_events IS 'Append-only log of terminal I/O events for replay';

-- migrate:down
DROP INDEX IF EXISTS idx_terminal_events_session_seq;
DROP TABLE IF EXISTS terminal_events;
DROP INDEX IF EXISTS idx_terminal_sessions_sandbox;
DROP INDEX IF EXISTS idx_terminal_sessions_status;
DROP INDEX IF EXISTS idx_terminal_sessions_project_user;
DROP TABLE IF EXISTS terminal_sessions;

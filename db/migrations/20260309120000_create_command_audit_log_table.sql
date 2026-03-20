-- migrate:up
CREATE TABLE command_audit_log (
    id SERIAL PRIMARY KEY,
    session_id VARCHAR(64) NOT NULL,
    user_id INTEGER NOT NULL,
    raw_command TEXT NOT NULL,
    parsed_command TEXT NOT NULL,
    exit_code INTEGER,
    duration_ms INTEGER,
    security_decision VARCHAR(20) NOT NULL DEFAULT 'ALLOWED',
    rule_matched VARCHAR(255),
    timestamp TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_audit_session ON command_audit_log(session_id);
CREATE INDEX idx_audit_user ON command_audit_log(user_id);
CREATE INDEX idx_audit_timestamp ON command_audit_log(timestamp);
CREATE INDEX idx_audit_security ON command_audit_log(security_decision);

-- migrate:down
DROP TABLE IF EXISTS command_audit_log;

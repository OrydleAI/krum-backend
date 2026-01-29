-- migrate:up

-- Rename accounts table fields to match NextAuth expectations
ALTER TABLE accounts RENAME COLUMN user_id TO "userId";
ALTER TABLE accounts RENAME COLUMN provider_account_id TO "providerAccountId";
ALTER TABLE accounts RENAME COLUMN refresh_token TO "refreshToken";
ALTER TABLE accounts RENAME COLUMN access_token TO "accessToken";
ALTER TABLE accounts RENAME COLUMN expires_at TO "expiresAt";
ALTER TABLE accounts RENAME COLUMN token_type TO "tokenType";
ALTER TABLE accounts RENAME COLUMN id_token TO "idToken";
ALTER TABLE accounts RENAME COLUMN session_state TO "sessionState";

-- Rename users table fields to match NextAuth expectations  
ALTER TABLE users RENAME COLUMN password_hash TO "passwordHash";
ALTER TABLE users RENAME COLUMN email_verified TO "emailVerified";

-- Rename sessions table fields to match NextAuth expectations
ALTER TABLE sessions RENAME COLUMN user_id TO "userId";
ALTER TABLE sessions RENAME COLUMN session_token TO "sessionToken";

-- Drop the created_at and updated_at columns as NextAuth doesn't use them
ALTER TABLE accounts DROP COLUMN created_at;
ALTER TABLE accounts DROP COLUMN updated_at;
ALTER TABLE users DROP COLUMN created_at;
ALTER TABLE users DROP COLUMN updated_at;
ALTER TABLE sessions DROP COLUMN created_at; 
ALTER TABLE sessions DROP COLUMN updated_at;
ALTER TABLE verification_tokens DROP COLUMN created_at;

-- Drop the triggers that are no longer needed
DROP TRIGGER IF EXISTS update_users_updated_at ON users;
DROP TRIGGER IF EXISTS update_accounts_updated_at ON accounts;
DROP TRIGGER IF EXISTS update_sessions_updated_at ON sessions;

-- Update indexes to match new field names
DROP INDEX IF EXISTS idx_accounts_user_id;
DROP INDEX IF EXISTS idx_sessions_user_id;
DROP INDEX IF EXISTS idx_sessions_token;

CREATE INDEX idx_accounts_userId ON accounts("userId");
CREATE INDEX idx_sessions_userId ON sessions("userId");
CREATE INDEX idx_sessions_sessionToken ON sessions("sessionToken");

-- migrate:down

-- Restore triggers
CREATE TRIGGER update_sessions_updated_at BEFORE UPDATE ON sessions FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_accounts_updated_at BEFORE UPDATE ON accounts FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();
CREATE TRIGGER update_users_updated_at BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- Restore created_at and updated_at columns
ALTER TABLE verification_tokens ADD COLUMN created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW();
ALTER TABLE sessions ADD COLUMN updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW();
ALTER TABLE sessions ADD COLUMN created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW();
ALTER TABLE users ADD COLUMN updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW();
ALTER TABLE users ADD COLUMN created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW();
ALTER TABLE accounts ADD COLUMN updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW();
ALTER TABLE accounts ADD COLUMN created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW();

-- Restore original indexes
DROP INDEX IF EXISTS idx_sessions_sessionToken;
DROP INDEX IF EXISTS idx_sessions_userId;
DROP INDEX IF EXISTS idx_accounts_userId;

CREATE INDEX idx_sessions_token ON sessions(session_token);
CREATE INDEX idx_sessions_user_id ON sessions(user_id);
CREATE INDEX idx_accounts_user_id ON accounts(user_id);

-- Restore original field names
ALTER TABLE sessions RENAME COLUMN "sessionToken" TO session_token;
ALTER TABLE sessions RENAME COLUMN "userId" TO user_id;

ALTER TABLE users RENAME COLUMN "emailVerified" TO email_verified;
ALTER TABLE users RENAME COLUMN "passwordHash" TO password_hash;

ALTER TABLE accounts RENAME COLUMN "sessionState" TO session_state;
ALTER TABLE accounts RENAME COLUMN "idToken" TO id_token;
ALTER TABLE accounts RENAME COLUMN "tokenType" TO token_type;
ALTER TABLE accounts RENAME COLUMN "expiresAt" TO expires_at;
ALTER TABLE accounts RENAME COLUMN "accessToken" TO access_token;
ALTER TABLE accounts RENAME COLUMN "refreshToken" TO refresh_token;
ALTER TABLE accounts RENAME COLUMN "providerAccountId" TO provider_account_id;
ALTER TABLE accounts RENAME COLUMN "userId" TO user_id;


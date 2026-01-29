-- migrate:up

-- Revert account table fields back to snake_case (what OAuth providers expect)
ALTER TABLE account RENAME COLUMN "userId" TO user_id;
ALTER TABLE account RENAME COLUMN "providerAccountId" TO provider_account_id;
ALTER TABLE account RENAME COLUMN "refreshToken" TO refresh_token;
ALTER TABLE account RENAME COLUMN "accessToken" TO access_token;
ALTER TABLE account RENAME COLUMN "expiresAt" TO expires_at;
ALTER TABLE account RENAME COLUMN "tokenType" TO token_type;
ALTER TABLE account RENAME COLUMN "idToken" TO id_token;
ALTER TABLE account RENAME COLUMN "sessionState" TO session_state;

-- Revert user table fields back to snake_case
ALTER TABLE "user" RENAME COLUMN "passwordHash" TO password_hash;
ALTER TABLE "user" RENAME COLUMN "emailVerified" TO email_verified;

-- Revert session table fields back to snake_case  
ALTER TABLE session RENAME COLUMN "userId" TO user_id;
ALTER TABLE session RENAME COLUMN "sessionToken" TO session_token;

-- Update indexes to match new field names
DROP INDEX IF EXISTS idx_accounts_userId;
DROP INDEX IF EXISTS idx_sessions_userId;
DROP INDEX IF EXISTS idx_sessions_sessionToken;

CREATE INDEX idx_accounts_user_id ON account(user_id);
CREATE INDEX idx_sessions_user_id ON session(user_id);
CREATE INDEX idx_sessions_session_token ON session(session_token);

-- migrate:down

-- Restore camelCase column names
ALTER TABLE account RENAME COLUMN user_id TO "userId";
ALTER TABLE account RENAME COLUMN provider_account_id TO "providerAccountId";
ALTER TABLE account RENAME COLUMN refresh_token TO "refreshToken";
ALTER TABLE account RENAME COLUMN access_token TO "accessToken";
ALTER TABLE account RENAME COLUMN expires_at TO "expiresAt";
ALTER TABLE account RENAME COLUMN token_type TO "tokenType";
ALTER TABLE account RENAME COLUMN id_token TO "idToken";
ALTER TABLE account RENAME COLUMN session_state TO "sessionState";

ALTER TABLE "user" RENAME COLUMN password_hash TO "passwordHash";
ALTER TABLE "user" RENAME COLUMN email_verified TO "emailVerified";

ALTER TABLE session RENAME COLUMN user_id TO "userId";
ALTER TABLE session RENAME COLUMN session_token TO "sessionToken";

-- Restore indexes
DROP INDEX IF EXISTS idx_accounts_user_id;
DROP INDEX IF EXISTS idx_sessions_user_id;
DROP INDEX IF EXISTS idx_sessions_session_token;

CREATE INDEX idx_accounts_userId ON account("userId");
CREATE INDEX idx_sessions_userId ON session("userId");
CREATE INDEX idx_sessions_sessionToken ON session("sessionToken");


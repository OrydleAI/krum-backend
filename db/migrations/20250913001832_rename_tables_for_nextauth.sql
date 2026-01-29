-- migrate:up

-- Rename tables to match NextAuth's expected model names (singular, lowercase)
ALTER TABLE accounts RENAME TO account;
ALTER TABLE sessions RENAME TO session;
ALTER TABLE users RENAME TO "user";
ALTER TABLE verification_tokens RENAME TO "verificationToken";

-- Update foreign key references to match new table names
-- Note: Foreign keys automatically update when tables are renamed

-- migrate:down

-- Restore original table names (plural)
ALTER TABLE "verificationToken" RENAME TO verification_tokens;
ALTER TABLE "user" RENAME TO users;
ALTER TABLE session RENAME TO sessions;
ALTER TABLE account RENAME TO accounts;


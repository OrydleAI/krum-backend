-- migrate:up

-- Remove chat_messages table as LangGraph handles messages directly
-- We'll only track project metadata and thread IDs, not individual messages
DROP TABLE IF EXISTS chat_messages;

-- Remove agent_config from projects as it's not needed
-- Projects will be simple containers, agent configuration handled by LangGraph
ALTER TABLE projects DROP COLUMN IF EXISTS agent_config;

-- Remove chat_threads table as we'll use a simpler project_threads metadata table
-- chat_threads was too complex and duplicated LangGraph thread functionality
DROP TABLE IF EXISTS chat_threads;

-- migrate:down

-- Recreate chat_threads table
CREATE TABLE chat_threads (
  id SERIAL PRIMARY KEY,
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES "user"(id) ON DELETE CASCADE,
  title VARCHAR(255),
  status VARCHAR(50) DEFAULT 'active',
  last_message_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX idx_chat_threads_project_id ON chat_threads(project_id);
CREATE INDEX idx_chat_threads_user_id ON chat_threads(user_id);

-- Recreate chat_messages table
CREATE TABLE chat_messages (
  id SERIAL PRIMARY KEY,
  thread_id INTEGER NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
  role VARCHAR(50) NOT NULL,
  content TEXT NOT NULL,
  metadata JSONB,
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX idx_chat_messages_thread_id ON chat_messages(thread_id);
CREATE INDEX idx_chat_messages_created_at ON chat_messages(created_at);

-- Re-add agent_config to projects
ALTER TABLE projects ADD COLUMN agent_config JSONB;


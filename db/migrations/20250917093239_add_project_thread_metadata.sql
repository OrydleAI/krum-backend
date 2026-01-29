-- migrate:up

-- Add latest_thread_id to projects table to track the active LangGraph thread
ALTER TABLE projects ADD COLUMN latest_thread_id VARCHAR(255);

-- Add counter for total threads in project for UI display
ALTER TABLE projects ADD COLUMN langgraph_thread_count INTEGER DEFAULT 0;

-- Create project_threads table for lightweight LangGraph thread metadata
-- This tracks thread IDs and basic info, NOT messages (LangGraph handles that)
CREATE TABLE project_threads (
  id SERIAL PRIMARY KEY,
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  langgraph_thread_id VARCHAR(255) NOT NULL UNIQUE, -- The actual LangGraph thread ID
  title VARCHAR(255),
  is_latest BOOLEAN DEFAULT FALSE, -- Only one per project should be true
  created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  last_message_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Indexes for performance
CREATE INDEX idx_project_threads_project_id ON project_threads(project_id);
CREATE INDEX idx_project_threads_latest ON project_threads(project_id, is_latest);
CREATE INDEX idx_project_threads_langgraph_id ON project_threads(langgraph_thread_id);

-- migrate:down

-- Remove project_threads table
DROP TABLE IF EXISTS project_threads;

-- Remove added columns from projects
ALTER TABLE projects DROP COLUMN IF EXISTS latest_thread_id;
ALTER TABLE projects DROP COLUMN IF EXISTS langgraph_thread_count;


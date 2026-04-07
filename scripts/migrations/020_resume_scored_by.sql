-- Track which scorer produced the resume match score
-- Values: 'gemini-2.5-pro-api', 'gemini-2.0-flash-api', 'claude-opus', 'gemini-cli'
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_scored_by TEXT;

-- Notify PostgREST to pick up schema changes
NOTIFY pgrst, 'reload schema';

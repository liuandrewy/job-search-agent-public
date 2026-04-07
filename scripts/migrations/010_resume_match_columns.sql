-- Add resume match columns to jobs table
-- These store per-job scores from Claude Code resume comparison

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_fit_score INTEGER;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_fit_reasoning TEXT;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_skills_gap TEXT[];
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_scored_at TIMESTAMPTZ;

-- Index for the resume match page (sorted by score DESC)
CREATE INDEX IF NOT EXISTS idx_jobs_resume_fit_score
  ON jobs(resume_fit_score DESC NULLS LAST)
  WHERE resume_fit_score IS NOT NULL;

-- Notify PostgREST to pick up schema changes
NOTIFY pgrst, 'reload schema';

-- Add flagged_for_rescore column to jobs table
-- Allows users to flag individual jobs for rescoring from the dashboard
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS flagged_for_rescore BOOLEAN DEFAULT false;

-- Partial index: only index rows where the flag is true (sparse, low overhead)
CREATE INDEX IF NOT EXISTS idx_jobs_flagged_rescore ON jobs (flagged_for_rescore) WHERE flagged_for_rescore = true;

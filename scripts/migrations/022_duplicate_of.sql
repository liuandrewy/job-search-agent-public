-- Add deduplication support to jobs table.
-- duplicate_of points to the "primary" job in a (title, company_name) group.
-- Primary jobs have duplicate_of IS NULL.
-- Duplicate jobs have duplicate_of = <primary job UUID>.

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS duplicate_of UUID REFERENCES jobs(id) ON DELETE SET NULL;

-- Partial index for the common query: fetch only non-duplicate jobs
CREATE INDEX IF NOT EXISTS idx_jobs_not_duplicate ON jobs(duplicate_of) WHERE duplicate_of IS NULL;

NOTIFY pgrst, 'reload schema';

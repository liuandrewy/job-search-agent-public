-- Add enrichment tracking to jobs table
-- Tracks which jobs have had their full description fetched

-- Add full description field (separate from snippet)
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS description_full TEXT;

-- Track when job was enriched
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS enriched_at TIMESTAMPTZ;

-- Index for finding unenriched Indeed jobs
CREATE INDEX IF NOT EXISTS idx_jobs_unenriched_indeed
ON jobs(first_seen_at DESC)
WHERE source = 'indeed' AND enriched_at IS NULL AND fit_category IN ('high', 'medium');

-- Index for enrichment queue ordering
CREATE INDEX IF NOT EXISTS idx_jobs_enrichment_queue
ON jobs(fit_category, first_seen_at DESC)
WHERE source = 'indeed' AND enriched_at IS NULL;

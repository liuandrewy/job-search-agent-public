-- 017_search_expansion.sql
-- Add location bucket and search track columns for multi-geo, multi-track search

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS location_bucket text;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS search_track text;

CREATE INDEX IF NOT EXISTS idx_jobs_location_bucket ON jobs(location_bucket);
CREATE INDEX IF NOT EXISTS idx_jobs_search_track ON jobs(search_track);

-- Backfill: all existing jobs are Austin/Remote strategy_ops
UPDATE jobs SET location_bucket = 'austin_remote' WHERE location_bucket IS NULL;
UPDATE jobs SET search_track = 'strategy_ops' WHERE search_track IS NULL;

NOTIFY pgrst, 'reload schema';

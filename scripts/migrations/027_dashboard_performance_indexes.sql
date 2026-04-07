-- Dashboard performance indexes
-- Speeds up the Discovered Jobs page default query (is_hidden + first_seen_at)
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_jobs_visible_first_seen
  ON jobs (first_seen_at DESC)
  WHERE is_hidden = false AND duplicate_of IS NULL;

-- Speeds up resume match count queries filtering by score
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_jobs_visible_score
  ON jobs (resume_fit_score)
  WHERE is_hidden = false;

-- Speeds up count queries filtering by location_bucket
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_jobs_visible_bucket
  ON jobs (location_bucket)
  WHERE is_hidden = false;

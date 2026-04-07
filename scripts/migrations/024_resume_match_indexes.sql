-- Migration 024: Add composite indexes for resume-match page queries
--
-- The /resume-match page fires 12 parallel Supabase queries, causing
-- "canceling statement due to statement timeout" errors. These indexes
-- cover the two main data queries and the count queries.

-- Scored jobs query: WHERE resume_fit_score >= 6 AND is_hidden = false
--   AND duplicate_of IS NULL ORDER BY resume_fit_score DESC
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_jobs_scored_visible
  ON jobs (resume_fit_score DESC)
  WHERE is_hidden = false AND duplicate_of IS NULL AND resume_fit_score IS NOT NULL;

-- Pending enrichment query: WHERE description_full IS NULL AND is_hidden = false
--   AND duplicate_of IS NULL AND location_bucket IS NOT NULL AND resume_fit_score IS NULL
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_jobs_pending_enrichment
  ON jobs (first_seen_at DESC)
  WHERE is_hidden = false AND duplicate_of IS NULL
    AND description_full IS NULL AND location_bucket IS NOT NULL
    AND resume_fit_score IS NULL;

-- Count queries: Various filters on is_hidden, location_bucket, resume_fit_score
-- This covers the overview count queries (hidden count, no-location count, score buckets)
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_jobs_visible_score
  ON jobs (resume_fit_score, location_bucket)
  WHERE is_hidden = false;

-- Hidden jobs count
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_jobs_hidden
  ON jobs (id)
  WHERE is_hidden = true;

-- Fix statement timeout on resume-match page scored jobs query.
-- The main query: WHERE resume_fit_score >= 6 AND is_hidden = false AND duplicate_of IS NULL
-- ORDER BY resume_fit_score DESC LIMIT 1000
-- Existing idx_jobs_visible_score only covers (resume_fit_score) WHERE is_hidden = false,
-- missing duplicate_of IS NULL — forcing expensive filter + sort on large table.

-- Covers the scored jobs query (resume_fit_score >= 6, ordered DESC)
CREATE INDEX IF NOT EXISTS idx_jobs_resume_match_scored
  ON jobs (resume_fit_score DESC)
  WHERE is_hidden = false AND duplicate_of IS NULL AND resume_fit_score IS NOT NULL;

-- Covers the filtered-out jobs query (passes_title_filter = false, location_bucket NOT NULL)
CREATE INDEX IF NOT EXISTS idx_jobs_resume_match_filtered
  ON jobs (resume_fit_score DESC NULLS LAST, first_seen_at DESC)
  WHERE is_hidden = false AND duplicate_of IS NULL AND passes_title_filter = false AND location_bucket IS NOT NULL;

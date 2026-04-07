-- Migration 058: Add triage_verdict to match-feed keyset index
-- Purpose: Fix statement timeout on /api/jobs/match-feed when filtering
-- by triage_verdict (the default query). Without this, PostgreSQL scans
-- the entire keyset index and filters triage_verdict in memory.

-- Primary index: triage_verdict + keyset pagination columns
CREATE INDEX IF NOT EXISTS idx_jobs_match_feed_triage_keyset
  ON jobs (triage_verdict, resume_fit_score DESC, updated_at DESC, id DESC)
  WHERE is_hidden = false
    AND duplicate_of IS NULL
    AND location_bucket IS NOT NULL
    AND resume_fit_score IS NOT NULL;

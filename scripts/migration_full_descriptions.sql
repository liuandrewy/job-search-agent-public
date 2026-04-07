-- Migration: Full Job Descriptions
-- Adds columns to store complete job descriptions for better LLM scoring and dashboard display.

-- Full description (HTML from Greenhouse/Lever/Ashby, plaintext for Workday)
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS description_full TEXT;

-- Timestamp for when the description was populated (NULL = not yet enriched)
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS enriched_at TIMESTAMPTZ;

-- Index for finding un-enriched jobs during backfill
CREATE INDEX IF NOT EXISTS idx_jobs_unenriched
  ON jobs(id) WHERE description_full IS NULL AND fit_category IS NOT NULL;

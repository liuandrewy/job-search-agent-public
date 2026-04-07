-- Migration: Add salary and team fields to jobs table
-- Run this in Supabase SQL Editor

-- Add salary fields
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS salary_min INTEGER;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS salary_max INTEGER;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS salary_currency VARCHAR(10) DEFAULT 'USD';
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS salary_text TEXT;

-- Add team field (separate from department)
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS team VARCHAR(255);

-- Add same fields to raw_jobs for tracking
ALTER TABLE raw_jobs ADD COLUMN IF NOT EXISTS salary_min INTEGER;
ALTER TABLE raw_jobs ADD COLUMN IF NOT EXISTS salary_max INTEGER;
ALTER TABLE raw_jobs ADD COLUMN IF NOT EXISTS salary_currency VARCHAR(10);
ALTER TABLE raw_jobs ADD COLUMN IF NOT EXISTS salary_text TEXT;
ALTER TABLE raw_jobs ADD COLUMN IF NOT EXISTS team VARCHAR(255);

-- Index for salary filtering (jobs with salary info)
CREATE INDEX IF NOT EXISTS idx_jobs_has_salary ON jobs(salary_min) WHERE salary_min IS NOT NULL;

COMMENT ON COLUMN jobs.salary_min IS 'Minimum salary in whole dollars (yearly equivalent)';
COMMENT ON COLUMN jobs.salary_max IS 'Maximum salary in whole dollars (yearly equivalent)';
COMMENT ON COLUMN jobs.salary_currency IS 'Currency code (default USD)';
COMMENT ON COLUMN jobs.salary_text IS 'Original salary text from posting for display';
COMMENT ON COLUMN jobs.team IS 'Team name (e.g., Growth, Platform) distinct from department';

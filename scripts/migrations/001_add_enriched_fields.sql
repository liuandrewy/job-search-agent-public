-- Migration: Add enriched ATS fields
-- Run this in Supabase SQL Editor

-- Add columns to raw_jobs table
ALTER TABLE raw_jobs ADD COLUMN IF NOT EXISTS department text;
ALTER TABLE raw_jobs ADD COLUMN IF NOT EXISTS posted_at timestamp;
ALTER TABLE raw_jobs ADD COLUMN IF NOT EXISTS employment_type text;
ALTER TABLE raw_jobs ADD COLUMN IF NOT EXISTS is_remote boolean DEFAULT false;

-- Add columns to jobs table (posted_at already exists, just add the others)
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS department text;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS employment_type text;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS is_remote boolean DEFAULT false;

-- Add index for remote jobs filter
CREATE INDEX IF NOT EXISTS idx_jobs_is_remote ON jobs(is_remote) WHERE is_remote = true;

-- Add index for posted_at sorting
CREATE INDEX IF NOT EXISTS idx_jobs_posted_at ON jobs(posted_at DESC NULLS LAST);

-- Migration: Add CHECK constraint on jobs.source to enforce valid values
-- Also normalizes any remaining mis-capitalized values
-- Run this manually in Supabase SQL Editor
-- Date: 2026-02-08

-- Step 0: Drop constraint if a previous attempt left it in a bad state
ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_source_valid;

-- Step 1: Normalize any existing bad values
UPDATE jobs SET source = 'greenhouse_api' WHERE lower(source) = 'greenhouse' AND source != 'greenhouse_api';
UPDATE jobs SET source = 'lever_api' WHERE lower(source) = 'lever' AND source != 'lever_api';
UPDATE jobs SET source = 'ashby_api' WHERE lower(source) = 'ashby' AND source != 'ashby_api';
UPDATE jobs SET source = 'workday_api' WHERE lower(source) = 'workday' AND source != 'workday_api';
UPDATE jobs SET source = 'smartrecruiters_api' WHERE lower(source) = 'smartrecruiters' AND source != 'smartrecruiters_api';
UPDATE jobs SET source = 'discovery_sprint' WHERE source = 'manual';

-- Step 2: Verify no unexpected values remain
SELECT source, COUNT(*) as count
FROM jobs
WHERE source NOT IN (
  'greenhouse_api','lever_api','ashby_api','workday_api','smartrecruiters_api',
  'builtin','wellfound','indeed','google_pse','chiefofstaff_network',
  'discovery_sprint','yc_discovered'
)
GROUP BY source
ORDER BY source;

-- Step 3: Add CHECK constraint to enforce valid source values
ALTER TABLE jobs
ADD CONSTRAINT jobs_source_valid CHECK (
  source IN (
    'greenhouse_api',
    'lever_api',
    'ashby_api',
    'workday_api',
    'smartrecruiters_api',
    'builtin',
    'wellfound',
    'indeed',
    'google_pse',
    'chiefofstaff_network',
    'discovery_sprint',
    'yc_discovered'
  )
);

-- Migration: Normalize source values in jobs table
-- Run this manually in Supabase SQL Editor
-- Date: 2026-02-05

-- Normalize old source values to new _api suffix format
UPDATE jobs SET source = 'greenhouse_api' WHERE source IN ('greenhouse', 'Greenhouse');
UPDATE jobs SET source = 'lever_api' WHERE source IN ('lever', 'Lever');
UPDATE jobs SET source = 'ashby_api' WHERE source IN ('ashby', 'Ashby');

-- Verify the changes
SELECT source, COUNT(*) as count
FROM jobs
GROUP BY source
ORDER BY source;

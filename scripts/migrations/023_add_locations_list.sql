-- Migration: Add locations_list column for multi-location role support
-- Purpose: Store all normalized locations for roles that cover multiple cities
-- Example: ["San Francisco, CA", "New York, NY", "Austin, TX"]

BEGIN;

-- Add new column
ALTER TABLE jobs ADD COLUMN locations_list TEXT[];

-- Add GIN index for performance when filtering by location array
CREATE INDEX idx_jobs_locations_list ON jobs USING GIN (locations_list);

-- Add comment for documentation
COMMENT ON COLUMN jobs.locations_list IS
  'Array of all normalized locations for this role.
   For multi-location roles, preserves information about all cities covered.
   Example: ["San Francisco, CA", "New York, NY"].
   Used for: location bucket assignment (based on first element), analytics, future filtering.
   Populated by Phase 5f data cleanup. Indexed for fast queries.';

COMMIT;

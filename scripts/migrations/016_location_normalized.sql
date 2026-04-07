-- Add normalized location column for canonical location filtering/sorting
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS location_normalized TEXT;
CREATE INDEX IF NOT EXISTS idx_jobs_location_normalized ON jobs(location_normalized);
NOTIFY pgrst, 'reload schema';

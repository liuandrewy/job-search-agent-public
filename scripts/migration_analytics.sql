-- Analytics migration: add source_stats JSONB column
ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS source_stats jsonb;

-- Optional: add is_seen column for future dashboard use
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS is_seen boolean DEFAULT false;

-- All required indexes already exist (IF NOT EXISTS is safe):
CREATE INDEX IF NOT EXISTS idx_job_sources_job_id ON job_sources(job_id);
CREATE INDEX IF NOT EXISTS idx_job_sources_raw_job_id ON job_sources(raw_job_id);
CREATE INDEX IF NOT EXISTS idx_raw_jobs_source ON raw_jobs(source);

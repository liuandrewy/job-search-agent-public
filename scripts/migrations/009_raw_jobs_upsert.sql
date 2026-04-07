-- 009: Convert raw_jobs from append-only log to live market snapshot
--
-- Adds first_seen_at / last_seen_at tracking and a unique constraint
-- on (source, apply_url) so save_raw_jobs can upsert instead of insert.
-- This keeps the table bounded at ~24K rows (current market) instead of
-- growing ~24K per pipeline run.

-- Step 1: Add new columns (nullable first for backfill)
ALTER TABLE raw_jobs ADD COLUMN IF NOT EXISTS first_seen_at TIMESTAMPTZ;
ALTER TABLE raw_jobs ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ;

-- Step 2: Backfill from created_at
UPDATE raw_jobs SET first_seen_at = created_at, last_seen_at = created_at
WHERE first_seen_at IS NULL;

-- Step 3: Set NOT NULL + defaults for future rows
ALTER TABLE raw_jobs ALTER COLUMN first_seen_at SET NOT NULL;
ALTER TABLE raw_jobs ALTER COLUMN first_seen_at SET DEFAULT NOW();
ALTER TABLE raw_jobs ALTER COLUMN last_seen_at SET NOT NULL;
ALTER TABLE raw_jobs ALTER COLUMN last_seen_at SET DEFAULT NOW();

-- Step 4: Deduplicate existing rows (keep the newest per source+apply_url)
-- Must run before adding unique constraint.
-- job_sources has FK to raw_jobs(id), so delete those links first.
DELETE FROM job_sources
WHERE raw_job_id NOT IN (
    SELECT DISTINCT ON (source, apply_url) id
    FROM raw_jobs
    ORDER BY source, apply_url, created_at DESC
);

DELETE FROM raw_jobs
WHERE id NOT IN (
    SELECT DISTINCT ON (source, apply_url) id
    FROM raw_jobs
    ORDER BY source, apply_url, created_at DESC
);

-- Step 5: Add unique constraint
ALTER TABLE raw_jobs ADD CONSTRAINT uq_raw_jobs_source_apply_url UNIQUE (source, apply_url);

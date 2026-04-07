-- Migration 007: Drop redundant indexes
--
-- idx_jobs_canonical_url is redundant because the UNIQUE constraint on
-- canonical_url already creates an implicit unique index.

DROP INDEX IF EXISTS idx_jobs_canonical_url;

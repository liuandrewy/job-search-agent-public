-- Migration: Convert VARCHAR(255) columns to TEXT
-- Fixes insert failures when values exceed 255 chars
-- (e.g. Greenhouse location field listing all 42 US states = 998 chars)

-- companies table
ALTER TABLE companies ALTER COLUMN name TYPE TEXT;
ALTER TABLE companies ALTER COLUMN ats_token TYPE TEXT;

-- raw_jobs table
ALTER TABLE raw_jobs ALTER COLUMN company_token TYPE TEXT;
ALTER TABLE raw_jobs ALTER COLUMN external_id TYPE TEXT;

-- jobs table
ALTER TABLE jobs ALTER COLUMN company_name TYPE TEXT;
ALTER TABLE jobs ALTER COLUMN location TYPE TEXT;
ALTER TABLE jobs ALTER COLUMN external_id TYPE TEXT;

-- pipeline_errors table
ALTER TABLE pipeline_errors ALTER COLUMN identifier TYPE TEXT;

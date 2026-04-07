-- Migration 015: Company Enrichment Schema
-- Allow companies without known ATS (for enrichment to fill in)
-- Add metadata columns for enrichment data

-- Make ats_provider and ats_token nullable
ALTER TABLE companies ALTER COLUMN ats_provider DROP NOT NULL;
ALTER TABLE companies ALTER COLUMN ats_token DROP NOT NULL;

-- Company metadata columns
ALTER TABLE companies ADD COLUMN IF NOT EXISTS open_role_count INTEGER;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS open_role_count_updated_at TIMESTAMPTZ;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS previous_role_count INTEGER;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS department_distribution JSONB;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS location_footprint TEXT[];
ALTER TABLE companies ADD COLUMN IF NOT EXISTS salary_range_min INTEGER;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS salary_range_max INTEGER;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS enrichment_method TEXT;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS enriched_at TIMESTAMPTZ;
ALTER TABLE companies ADD COLUMN IF NOT EXISTS domain TEXT;

-- Notify PostgREST to pick up schema changes
NOTIFY pgrst, 'reload schema';

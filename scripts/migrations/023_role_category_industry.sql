-- Migration 023: Add role_category to jobs and industry to companies
-- Enables Role Type x Industry heatmap on analytics page

-- Add role_category to jobs table
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS role_category TEXT;

-- Add industry to companies table
ALTER TABLE companies ADD COLUMN IF NOT EXISTS industry TEXT;

-- Indexes for analytics aggregation queries
CREATE INDEX IF NOT EXISTS idx_jobs_role_category ON jobs (role_category) WHERE role_category IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_companies_industry ON companies (industry) WHERE industry IS NOT NULL;

-- Notify PostgREST to pick up schema changes
NOTIFY pgrst, 'reload schema';

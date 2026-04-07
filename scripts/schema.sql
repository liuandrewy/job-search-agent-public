-- Job Search Agent Database Schema
-- Run this in Supabase SQL Editor to create all tables

-- Enable UUID extension
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ============================================
-- Companies Table
-- Tracks companies we monitor for job postings
-- ============================================
CREATE TABLE IF NOT EXISTS companies (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name TEXT NOT NULL,
    ats_provider VARCHAR(50) NOT NULL CHECK (ats_provider IN ('greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters')),
    ats_token TEXT NOT NULL,
    careers_url TEXT,
    is_active BOOLEAN NOT NULL DEFAULT true,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Unique constraint on provider + token combination
    CONSTRAINT unique_ats_provider_token UNIQUE (ats_provider, ats_token)
);

-- Index for active companies lookup
CREATE INDEX IF NOT EXISTS idx_companies_active ON companies(is_active) WHERE is_active = true;
CREATE INDEX IF NOT EXISTS idx_companies_ats_provider ON companies(ats_provider);

-- ============================================
-- Pipeline Runs Table
-- Tracks each execution of the job search pipeline
-- ============================================
CREATE TABLE IF NOT EXISTS pipeline_runs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    status VARCHAR(50) NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'completed', 'failed')),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    jobs_discovered INTEGER DEFAULT 0,
    jobs_new INTEGER DEFAULT 0,
    jobs_scored INTEGER DEFAULT 0,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Index for recent runs lookup
CREATE INDEX IF NOT EXISTS idx_pipeline_runs_started_at ON pipeline_runs(started_at DESC);
CREATE INDEX IF NOT EXISTS idx_pipeline_runs_status ON pipeline_runs(status);

-- ============================================
-- Raw Jobs Table
-- Live market snapshot: one row per (source, apply_url).
-- Upserted each pipeline run; first_seen_at/last_seen_at track freshness.
-- ============================================
CREATE TABLE IF NOT EXISTS raw_jobs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    run_id UUID NOT NULL REFERENCES pipeline_runs(id) ON DELETE CASCADE,
    source VARCHAR(100) NOT NULL,
    title VARCHAR(500) NOT NULL,
    apply_url TEXT NOT NULL,
    snippet TEXT,
    company_token TEXT,
    external_id TEXT,
    raw_data JSONB DEFAULT '{}',
    department TEXT,
    posted_at TIMESTAMPTZ,
    employment_type TEXT,
    is_remote BOOLEAN DEFAULT false,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT uq_raw_jobs_source_apply_url UNIQUE (source, apply_url)
);

-- Indexes for raw jobs
CREATE INDEX IF NOT EXISTS idx_raw_jobs_run_id ON raw_jobs(run_id);
CREATE INDEX IF NOT EXISTS idx_raw_jobs_source ON raw_jobs(source);

-- ============================================
-- Jobs Table (Canonical)
-- Deduplicated job postings with scoring
-- ============================================
CREATE TABLE IF NOT EXISTS jobs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    canonical_url TEXT NOT NULL UNIQUE,
    title VARCHAR(500) NOT NULL,
    company_name TEXT NOT NULL,
    company_id UUID REFERENCES companies(id) ON DELETE SET NULL,
    location TEXT,
    description_snippet TEXT,
    posted_at TIMESTAMPTZ,
    source VARCHAR(100) NOT NULL,
    external_id TEXT,
    department TEXT,
    team TEXT,
    employment_type TEXT,
    is_remote BOOLEAN DEFAULT false,

    -- Salary fields
    salary_min INTEGER,
    salary_max INTEGER,
    salary_currency VARCHAR(10) DEFAULT 'USD',
    salary_text TEXT,

    -- Role tier (primary = core strategy/ops, desperate = adjacent roles)
    role_tier VARCHAR(20) DEFAULT 'primary' CHECK (role_tier IN ('primary', 'desperate')),

    -- Scoring fields
    fit_category VARCHAR(50) CHECK (fit_category IN ('high', 'medium', 'low', 'exclude')),
    fit_reasoning TEXT,
    scored_at TIMESTAMPTZ,

    -- User interaction fields
    is_hidden BOOLEAN NOT NULL DEFAULT false,
    is_applied BOOLEAN NOT NULL DEFAULT false,
    notes TEXT,

    -- Timestamps
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes for jobs
CREATE INDEX IF NOT EXISTS idx_jobs_canonical_url ON jobs(canonical_url);
CREATE INDEX IF NOT EXISTS idx_jobs_fit_category ON jobs(fit_category);
CREATE INDEX IF NOT EXISTS idx_jobs_company_id ON jobs(company_id);
CREATE INDEX IF NOT EXISTS idx_jobs_unscored ON jobs(id) WHERE fit_category IS NULL;
CREATE INDEX IF NOT EXISTS idx_jobs_high_fit ON jobs(updated_at DESC) WHERE fit_category = 'high' AND is_hidden = false;
CREATE INDEX IF NOT EXISTS idx_jobs_company_name ON jobs(company_name);
CREATE INDEX IF NOT EXISTS idx_jobs_is_remote ON jobs(is_remote) WHERE is_remote = true;
CREATE INDEX IF NOT EXISTS idx_jobs_posted_at ON jobs(posted_at DESC NULLS LAST);

-- ============================================
-- Job Sources Table
-- Links raw jobs to their canonical job
-- ============================================
CREATE TABLE IF NOT EXISTS job_sources (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    raw_job_id UUID NOT NULL REFERENCES raw_jobs(id) ON DELETE CASCADE,
    job_id UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Prevent duplicate links
    CONSTRAINT unique_raw_to_canonical UNIQUE (raw_job_id, job_id)
);

-- Indexes for job sources
CREATE INDEX IF NOT EXISTS idx_job_sources_job_id ON job_sources(job_id);
CREATE INDEX IF NOT EXISTS idx_job_sources_raw_job_id ON job_sources(raw_job_id);

-- ============================================
-- Pipeline Errors Table
-- Logs errors that occur during pipeline execution
-- ============================================
CREATE TABLE IF NOT EXISTS pipeline_errors (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    run_id UUID NOT NULL REFERENCES pipeline_runs(id) ON DELETE CASCADE,
    source VARCHAR(100) NOT NULL,
    identifier TEXT,
    error_type VARCHAR(100) NOT NULL,
    message TEXT NOT NULL,
    stack_trace TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes for pipeline errors
CREATE INDEX IF NOT EXISTS idx_pipeline_errors_run_id ON pipeline_errors(run_id);
CREATE INDEX IF NOT EXISTS idx_pipeline_errors_source ON pipeline_errors(source);
CREATE INDEX IF NOT EXISTS idx_pipeline_errors_created_at ON pipeline_errors(created_at DESC);

-- ============================================
-- Row Level Security (Optional)
-- Enable if using Supabase Auth for dashboard
-- ============================================

-- Enable RLS on all tables (disabled by default, enable if needed)
-- ALTER TABLE companies ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE jobs ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE raw_jobs ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE pipeline_runs ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE pipeline_errors ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE job_sources ENABLE ROW LEVEL SECURITY;

-- ============================================
-- Updated At Trigger
-- Automatically updates updated_at timestamp
-- ============================================
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Apply trigger to tables with updated_at
DROP TRIGGER IF EXISTS update_companies_updated_at ON companies;
CREATE TRIGGER update_companies_updated_at
    BEFORE UPDATE ON companies
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_jobs_updated_at ON jobs;
CREATE TRIGGER update_jobs_updated_at
    BEFORE UPDATE ON jobs
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- Migration: Add job_profile table for configurable LLM scoring criteria
-- Run this in Supabase SQL Editor

CREATE TABLE IF NOT EXISTS job_profile (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id TEXT NOT NULL DEFAULT 'default',

    -- Target criteria
    target_roles TEXT NOT NULL DEFAULT '',
    excluded_roles TEXT NOT NULL DEFAULT '',
    location_preferences TEXT NOT NULL DEFAULT '',
    seniority_min_years INTEGER NOT NULL DEFAULT 0,
    seniority_max_years INTEGER NOT NULL DEFAULT 15,
    additional_instructions TEXT NOT NULL DEFAULT '',

    -- Timestamps
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- One profile per user
    CONSTRAINT job_profile_user_unique UNIQUE (user_id)
);

-- Insert default profile
INSERT INTO job_profile (
    user_id,
    target_roles,
    excluded_roles,
    location_preferences,
    seniority_min_years,
    seniority_max_years,
    additional_instructions
) VALUES (
    'default',
    'Strategy & Operations / BizOps
Chief of Staff
Business Operations
Strategic Planning
Corporate Strategy
General Management',
    'Engineering roles (Software Engineer, DevOps, SRE, etc.)
Sales roles (Sales Ops, Account Executive, SDR, etc.)
Customer-facing ops (Customer Success Ops, Support Ops)
Marketing roles
HR/People Ops
Finance/Accounting (unless strategic finance)
IT Operations
Facilities/Office Operations
Recruiting/Talent Acquisition',
    'Austin, TX (preferred)
Remote (acceptable)
Other Texas cities (acceptable)
Other US locations (less preferred)',
    3,
    10,
    'Focus on tech companies and growth-stage startups.
Cross-functional coordination and executive support roles are a plus.'
) ON CONFLICT (user_id) DO NOTHING;

-- Enable RLS
ALTER TABLE job_profile ENABLE ROW LEVEL SECURITY;

-- Allow all for service role
CREATE POLICY "Allow all for service role" ON job_profile FOR ALL USING (true);

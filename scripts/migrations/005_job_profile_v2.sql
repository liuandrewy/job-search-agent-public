-- Migration: Update job_profile table for v2 prompt structure
-- Run this in Supabase SQL Editor

-- Add new columns for v2 prompt
ALTER TABLE job_profile
ADD COLUMN IF NOT EXISTS background TEXT DEFAULT '',
ADD COLUMN IF NOT EXISTS target_criteria TEXT DEFAULT '',
ADD COLUMN IF NOT EXISTS exclusion_criteria TEXT DEFAULT '';

-- Update the default profile with v2 content
UPDATE job_profile SET
    background = '3-8 years in Strategy & Operations at tech companies. Has held titles like "Strategy & Ops," "Business Operations," "Chief of Staff." Experience spans strategic planning, cross-functional program management, executive decision support, and building operational infrastructure. Currently building AI agent tooling (Python, Supabase, Vercel) as a skill acquisition project.',
    target_criteria = '- Roles where the core job is thinking about the business, not running a functional silo
- Cross-functional scope (works across teams, not embedded in one)
- Proximity to leadership and strategic decisions
- Companies in tech, AI/ML, or tech-adjacent industries
- Located in Austin, TX or fully remote (US)
- Seniority: Manager through Director level (3-10 years experience range)
- Compensation: $120K+ base (or startup equity-adjusted equivalent)',
    exclusion_criteria = '- Functional operations roles where "Operations" means running one department''s processes (Sales Ops, Customer Ops, HR Ops, IT Ops, DevOps, ML Ops, Revenue Ops, Marketing Ops)
- Entry-level roles (Coordinator, Associate, Junior, Analyst I)
- C-suite roles (CEO, COO, CFO, CTO)
- Senior Director+ or VP roles requiring 10+ years experience
- Individual contributor roles in engineering, design, data science, or product
- Roles in recruiting, marketing execution, sales, or customer support
- Roles at non-tech companies unless the role itself is tech/AI-focused'
WHERE user_id = 'default';

-- Insert default if it doesn't exist
INSERT INTO job_profile (
    user_id,
    background,
    target_criteria,
    exclusion_criteria,
    seniority_min_years,
    seniority_max_years
) VALUES (
    'default',
    '3-8 years in Strategy & Operations at tech companies. Has held titles like "Strategy & Ops," "Business Operations," "Chief of Staff." Experience spans strategic planning, cross-functional program management, executive decision support, and building operational infrastructure. Currently building AI agent tooling (Python, Supabase, Vercel) as a skill acquisition project.',
    '- Roles where the core job is thinking about the business, not running a functional silo
- Cross-functional scope (works across teams, not embedded in one)
- Proximity to leadership and strategic decisions
- Companies in tech, AI/ML, or tech-adjacent industries
- Located in Austin, TX or fully remote (US)
- Seniority: Manager through Director level (3-10 years experience range)
- Compensation: $120K+ base (or startup equity-adjusted equivalent)',
    '- Functional operations roles where "Operations" means running one department''s processes (Sales Ops, Customer Ops, HR Ops, IT Ops, DevOps, ML Ops, Revenue Ops, Marketing Ops)
- Entry-level roles (Coordinator, Associate, Junior, Analyst I)
- C-suite roles (CEO, COO, CFO, CTO)
- Senior Director+ or VP roles requiring 10+ years experience
- Individual contributor roles in engineering, design, data science, or product
- Roles in recruiting, marketing execution, sales, or customer support
- Roles at non-tech companies unless the role itself is tech/AI-focused',
    3,
    10
) ON CONFLICT (user_id) DO NOTHING;

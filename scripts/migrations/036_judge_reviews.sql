-- Migration: Add judge_reviews table for blind Kimi judge assessments
-- Run this in Supabase SQL Editor

CREATE TABLE IF NOT EXISTS judge_reviews (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  model TEXT NOT NULL DEFAULT 'kimi',

  -- Independent assessment (blind - no existing grades seen)
  verdict TEXT NOT NULL CHECK (verdict IN ('strong_fit', 'good_fit', 'marginal', 'poor_fit')),
  confidence TEXT NOT NULL CHECK (confidence IN ('high', 'medium', 'low')),
  adjusted_coverage INTEGER CHECK (adjusted_coverage BETWEEN 0 AND 100),

  -- Structured assessment
  narrative_fit TEXT NOT NULL,
  hiring_manager_reaction TEXT NOT NULL,
  strongest_signal TEXT,
  red_flag TEXT,
  one_liner TEXT NOT NULL,

  -- Requirement-level audit (judge extracts its own view)
  key_requirements JSONB NOT NULL DEFAULT '[]'::jsonb,
  requirement_gaps JSONB NOT NULL DEFAULT '[]'::jsonb,

  -- Industry assessment
  industry_fit TEXT CHECK (industry_fit IS NULL OR industry_fit IN ('strong', 'moderate', 'weak')),
  industry_reasoning TEXT,

  -- Metadata
  thinking_trace TEXT,
  scored_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  UNIQUE(job_id, model)
);

-- Note: UNIQUE(job_id, model) already provides an index on job_id.
-- Only add query-driven indexes for dashboard/reporting patterns.
CREATE INDEX IF NOT EXISTS idx_judge_reviews_verdict ON judge_reviews(verdict);

ALTER TABLE judge_reviews ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS "Allow all for service role" ON judge_reviews;
CREATE POLICY "Allow all for service role" ON judge_reviews FOR ALL USING (true);

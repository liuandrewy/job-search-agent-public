-- Migration: Add job_feedback table and feedback_preferences to job_profile
-- Run this in Supabase SQL Editor

-- Table for storing feedback chat sessions per job
CREATE TABLE IF NOT EXISTS job_feedback (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  job_id UUID REFERENCES jobs(id) ON DELETE CASCADE,
  messages JSONB NOT NULL,
  extracted_preferences JSONB,
  created_at TIMESTAMPTZ DEFAULT NOW()
);

-- Index for looking up feedback by job
CREATE INDEX IF NOT EXISTS idx_job_feedback_job_id ON job_feedback(job_id);

-- Enable RLS
ALTER TABLE job_feedback ENABLE ROW LEVEL SECURITY;
CREATE POLICY "Allow all for service role" ON job_feedback FOR ALL USING (true);

-- Add feedback_preferences column to job_profile for aggregated preferences
ALTER TABLE job_profile ADD COLUMN IF NOT EXISTS feedback_preferences TEXT;

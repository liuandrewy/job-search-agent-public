-- Migration 026: Add enrichment failure reason tracking
-- Stores per-job failure reasons when enrichment fails (expired job, rate limit, parse error, etc.)
-- Run in Supabase SQL editor.

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS enrichment_failure_reason TEXT;

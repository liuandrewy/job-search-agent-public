-- Migration: Token Health Monitoring
-- Adds zero_result_streak column to companies table for tracking
-- consecutive pipeline runs where a company yields zero relevant jobs.

ALTER TABLE companies ADD COLUMN IF NOT EXISTS zero_result_streak INTEGER NOT NULL DEFAULT 0;

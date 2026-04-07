-- Migration 052: Auto-Apply form probing columns + unique constraint
-- Extends apply_queue (from migration 019) with form inspection and ATS routing fields

ALTER TABLE apply_queue
  ADD COLUMN IF NOT EXISTS form_complexity TEXT
    CHECK (form_complexity IN ('simple', 'complex', 'unknown', 'error')),
  ADD COLUMN IF NOT EXISTS form_probed_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS form_fields_json JSONB,
  ADD COLUMN IF NOT EXISTS ats_provider TEXT,
  ADD COLUMN IF NOT EXISTS ats_token TEXT,
  ADD COLUMN IF NOT EXISTS ats_job_id TEXT,
  ADD COLUMN IF NOT EXISTS applied_at TIMESTAMPTZ,
  ADD COLUMN IF NOT EXISTS ats_confirmation_id TEXT;

-- Prevent duplicate queueing of same job in same session
CREATE UNIQUE INDEX IF NOT EXISTS uq_apply_queue_session_job
  ON apply_queue(session_id, job_id);

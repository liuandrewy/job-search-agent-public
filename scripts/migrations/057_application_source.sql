-- Add source column to distinguish manual vs auto-applied applications
ALTER TABLE applications
  ADD COLUMN IF NOT EXISTS source text NOT NULL DEFAULT 'manual';

-- Backfill: everything from Light onward (2026-03-23T23:26:16) is agent-applied
UPDATE applications
SET source = 'agent'
WHERE created_at >= '2026-03-23T23:26:16.363'::timestamptz;

-- Add check constraint
ALTER TABLE applications
  ADD CONSTRAINT applications_source_check
  CHECK (source IN ('manual', 'agent'));

COMMENT ON COLUMN applications.source IS 'How the application was created: manual (user) or agent (auto-apply)';

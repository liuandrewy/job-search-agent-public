-- Add preference dimension scores for resume matching
-- These assess candidate work-style fit beyond resume qualifications

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_energy_fit INTEGER;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_autonomy_fit INTEGER;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_sustainability_fit INTEGER;

-- Notify PostgREST to pick up schema changes
NOTIFY pgrst, 'reload schema';

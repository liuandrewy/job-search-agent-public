-- Add structured dimension scores and metadata for resume matching
-- These give the LLM response more structure and auditability

-- Dimension scores (1-10 each)
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_role_fit INTEGER;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_seniority_fit INTEGER;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_industry_fit INTEGER;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_skills_fit INTEGER;

-- Metadata flags
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_description_quality TEXT;  -- 'full', 'snippet', 'none'
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_seniority_match TEXT;      -- 'under', 'match', 'over'
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS resume_salary_available BOOLEAN;

-- Notify PostgREST to pick up schema changes
NOTIFY pgrst, 'reload schema';

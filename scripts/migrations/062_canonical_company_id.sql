-- Add canonical_company_id to companies table.
-- When set, this company is an alias — all jobs should be linked
-- to the canonical company instead.
-- Donor rows stay active for ATS discovery but jobs get re-pointed.

ALTER TABLE companies
  ADD COLUMN IF NOT EXISTS canonical_company_id UUID REFERENCES companies(id);

-- Index for fast lookups during resolution
CREATE INDEX IF NOT EXISTS idx_companies_canonical
  ON companies(canonical_company_id)
  WHERE canonical_company_id IS NOT NULL;

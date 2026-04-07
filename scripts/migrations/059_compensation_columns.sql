-- Add structured compensation columns to applications
-- salary_min/salary_max = base salary range (integers, annual)
-- bonus_pct = target bonus percentage (e.g. 15.0 = 15%)
-- equity_notes = free text for RSUs, options, vesting, etc.

ALTER TABLE applications
  ADD COLUMN IF NOT EXISTS salary_min integer,
  ADD COLUMN IF NOT EXISTS salary_max integer,
  ADD COLUMN IF NOT EXISTS bonus_pct numeric(5,2),
  ADD COLUMN IF NOT EXISTS equity_notes text;

COMMENT ON COLUMN applications.salary_min IS 'Base salary low end (annual, USD)';
COMMENT ON COLUMN applications.salary_max IS 'Base salary high end (annual, USD)';
COMMENT ON COLUMN applications.bonus_pct IS 'Target bonus percentage (e.g. 15.00 = 15%)';
COMMENT ON COLUMN applications.equity_notes IS 'Equity details: RSUs, options, vesting schedule, etc.';

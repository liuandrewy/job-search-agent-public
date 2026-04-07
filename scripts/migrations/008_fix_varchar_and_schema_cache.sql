-- Migration 008: Convert remaining VARCHAR(255) columns to TEXT + refresh schema cache
-- Fixes: 3 insert_error (varchar overflow) + 193 PGRST204 errors (stale schema cache)

-- Convert remaining varchar(255) columns missed by migration 006
ALTER TABLE jobs ALTER COLUMN team TYPE TEXT;
ALTER TABLE raw_jobs ALTER COLUMN team TYPE TEXT;

-- Refresh PostgREST schema cache so it picks up all column changes
-- (salary_text, team, salary_currency were added but never cached)
NOTIFY pgrst, 'reload schema';

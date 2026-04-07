-- Add 'smartrecruiters' to the ats_provider check constraint
ALTER TABLE companies DROP CONSTRAINT IF EXISTS companies_ats_provider_check;
ALTER TABLE companies ADD CONSTRAINT companies_ats_provider_check
    CHECK (ats_provider IN ('greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters'));

-- Fix ServiceNow record (was inserted as 'workday' workaround)
UPDATE companies
SET ats_provider = 'smartrecruiters'
WHERE name = 'ServiceNow' AND ats_provider = 'workday' AND ats_token = 'servicenow';

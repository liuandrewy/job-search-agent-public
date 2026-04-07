-- Migration 060: Add workable, gem, recruitee, pinpoint ATS providers
-- and new source keys for jobs table

-- Expand companies.ats_provider CHECK constraint
ALTER TABLE companies DROP CONSTRAINT IF EXISTS companies_ats_provider_check;
ALTER TABLE companies ADD CONSTRAINT companies_ats_provider_check
    CHECK (ats_provider IN (
        'greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters',
        'workable', 'gem', 'recruitee', 'pinpoint',
        'manual'
    ));

-- Expand jobs.source CHECK constraint
ALTER TABLE jobs DROP CONSTRAINT IF EXISTS jobs_source_valid;
ALTER TABLE jobs ADD CONSTRAINT jobs_source_valid CHECK (
    source IN (
        'greenhouse_api', 'lever_api', 'ashby_api', 'workday_api', 'smartrecruiters_api',
        'workable_api', 'gem_api', 'recruitee_api', 'pinpoint_api',
        'builtin', 'wellfound', 'indeed', 'google_pse',
        'chiefofstaff_network', 'discovery_sprint', 'discovery_sprint_unverified', 'yc_discovered',
        'manual', 'themuse', 'hn_who_is_hiring'
    )
);

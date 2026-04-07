-- Migration 063: Add passes_title_filter to jobs_match_eligible_v1 view
-- Purpose: Jobs that fail the title filter (FP&A, accounting, etc.) should not
-- appear on the JD match page. Previously the view did not enforce this,
-- allowing title-excluded jobs to leak through when triage PASSed them.

CREATE OR REPLACE VIEW public.jobs_match_eligible_v1 AS
SELECT
  id, company_id, company_name, title, location, location_normalized, canonical_url,
  source, fit_category, external_id, enriched_at, is_hidden, is_applied,
  notes, first_seen_at, last_seen_at, created_at, updated_at, posted_at, department, team,
  employment_type, is_remote, role_tier, salary_min, salary_max, salary_currency, salary_text,
  application_id, location_bucket, search_track, passes_title_filter, resume_fit_score,
  resume_fit_reasoning, resume_skills_gap, resume_scored_at, resume_role_fit, resume_seniority_fit,
  resume_industry_fit, resume_skills_fit, resume_energy_fit,
  resume_autonomy_fit, resume_sustainability_fit,
  resume_likelihood_score, resume_description_quality,
  resume_seniority_match, resume_salary_available, resume_scored_by,
  duplicate_of, flagged_for_rescore, jd_requirements, outbound_url,
  (description_full IS NOT NULL) AS has_jd,
  triage_verdict
FROM jobs
WHERE is_hidden = false
  AND duplicate_of IS NULL
  AND location_bucket IS NOT NULL
  AND resume_fit_score IS NOT NULL
  AND passes_title_filter = true;

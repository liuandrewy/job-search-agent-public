-- Migration 034: Reconcile Greenhouse host aliases (job-boards(.eu) -> boards)
--
-- Goals:
-- 1) Normalize Greenhouse host aliases to boards.greenhouse.io.
-- 2) Merge duplicate rows that differ only by Greenhouse host alias.
-- 3) Re-point dependent foreign keys and hide donor rows as duplicates.
-- 4) Add a guardrail unique index on normalized Greenhouse alias URLs.

BEGIN;

CREATE TEMP TABLE tmp_gh_alias_counts (
  name text PRIMARY KEY,
  value bigint NOT NULL
) ON COMMIT DROP;

CREATE TEMP TABLE tmp_gh_alias_rows ON COMMIT DROP AS
SELECT
  j.id,
  j.canonical_url,
  regexp_replace(
    j.canonical_url,
    '^https?://job-boards(\.eu)?\.greenhouse\.io',
    'https://boards.greenhouse.io',
    'i'
  ) AS normalized_url,
  split_part(regexp_replace(j.canonical_url, '^https?://', ''), '/', 1) AS host,
  CASE
    WHEN split_part(regexp_replace(j.canonical_url, '^https?://', ''), '/', 1) = 'boards.greenhouse.io' THEN 0
    ELSE 1
  END AS host_rank,
  CASE WHEN j.resume_fit_score IS NOT NULL THEN 1 ELSE 0 END AS has_score,
  COALESCE(j.resume_fit_score, 0) AS score_value,
  CASE WHEN COALESCE(j.is_applied, false) OR j.application_id IS NOT NULL THEN 1 ELSE 0 END AS is_tracked,
  j.first_seen_at
FROM public.jobs j
WHERE j.canonical_url ~* '^https?://(job-boards(\.eu)?\.greenhouse\.io|boards\.greenhouse\.io)/';

INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'alias_rows_considered', count(*) FROM tmp_gh_alias_rows;

CREATE TEMP TABLE tmp_gh_primary ON COMMIT DROP AS
SELECT normalized_url, primary_id
FROM (
  SELECT
    r.normalized_url,
    r.id AS primary_id,
    row_number() OVER (
      PARTITION BY r.normalized_url
      ORDER BY
        r.host_rank ASC,
        r.is_tracked DESC,
        r.has_score DESC,
        r.score_value DESC,
        r.first_seen_at ASC NULLS LAST,
        r.id ASC
    ) AS rn
  FROM tmp_gh_alias_rows r
) ranked
WHERE rn = 1;

CREATE TEMP TABLE tmp_gh_alias_map ON COMMIT DROP AS
SELECT
  p.primary_id,
  r.id AS donor_id
FROM tmp_gh_alias_rows r
JOIN tmp_gh_primary p
  ON p.normalized_url = r.normalized_url
WHERE r.id <> p.primary_id;

INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'collision_pairs', count(*) FROM tmp_gh_alias_map;

-- Canonicalize primary URL host to boards.greenhouse.io
WITH updated AS (
  UPDATE public.jobs j
  SET canonical_url = p.normalized_url,
      updated_at = now()
  FROM tmp_gh_primary p
  WHERE j.id = p.primary_id
    AND j.canonical_url IS DISTINCT FROM p.normalized_url
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'primary_urls_canonicalized', count(*) FROM updated;

CREATE TEMP TABLE tmp_gh_alias_best_donor ON COMMIT DROP AS
SELECT primary_id, donor_id
FROM (
  SELECT
    m.primary_id,
    m.donor_id,
    row_number() OVER (
      PARTITION BY m.primary_id
      ORDER BY
        CASE WHEN d.resume_fit_score IS NOT NULL THEN 1 ELSE 0 END DESC,
        COALESCE(d.resume_fit_score, 0) DESC,
        CASE WHEN COALESCE(d.is_applied, false) OR d.application_id IS NOT NULL THEN 1 ELSE 0 END DESC,
        d.first_seen_at ASC NULLS LAST,
        d.id ASC
    ) AS rn
  FROM tmp_gh_alias_map m
  JOIN public.jobs d
    ON d.id = m.donor_id
) ranked
WHERE rn = 1;

-- Carry donor fields onto primary rows
WITH updated AS (
  UPDATE public.jobs p
  SET
    company_id = COALESCE(p.company_id, d.company_id),
    location = COALESCE(p.location, d.location),
    description_snippet = COALESCE(p.description_snippet, d.description_snippet),
    posted_at = COALESCE(p.posted_at, d.posted_at),
    source = COALESCE(p.source, d.source),
    external_id = COALESCE(p.external_id, d.external_id),
    department = COALESCE(p.department, d.department),
    employment_type = COALESCE(p.employment_type, d.employment_type),
    is_remote = COALESCE(p.is_remote, d.is_remote, false),
    salary_min = COALESCE(p.salary_min, d.salary_min),
    salary_max = COALESCE(p.salary_max, d.salary_max),
    salary_currency = COALESCE(p.salary_currency, d.salary_currency),
    salary_text = COALESCE(p.salary_text, d.salary_text),
    team = COALESCE(p.team, d.team),
    description_html = COALESCE(p.description_html, d.description_html),
    role_tier = COALESCE(p.role_tier, d.role_tier),
    description_full = COALESCE(p.description_full, d.description_full),
    enriched_at = COALESCE(p.enriched_at, d.enriched_at),
    notes = COALESCE(p.notes, d.notes),
    first_seen_at = COALESCE(LEAST(p.first_seen_at, d.first_seen_at), p.first_seen_at, d.first_seen_at),
    last_seen_at = COALESCE(GREATEST(p.last_seen_at, d.last_seen_at), p.last_seen_at, d.last_seen_at),
    location_normalized = COALESCE(p.location_normalized, d.location_normalized),
    location_bucket = COALESCE(p.location_bucket, d.location_bucket),
    search_track = COALESCE(p.search_track, d.search_track),
    role_category = COALESCE(p.role_category, d.role_category),
    locations_list = COALESCE(p.locations_list, d.locations_list),
    passes_title_filter = COALESCE(p.passes_title_filter, d.passes_title_filter),
    enrichment_failure_reason = COALESCE(p.enrichment_failure_reason, d.enrichment_failure_reason),
    jd_requirements = COALESCE(p.jd_requirements, d.jd_requirements),
    triage_verdict = COALESCE(p.triage_verdict, d.triage_verdict),
    triage_fail_reason = COALESCE(p.triage_fail_reason, d.triage_fail_reason),
    triage_run_at = COALESCE(p.triage_run_at, d.triage_run_at),
    resume_fit_score = COALESCE(p.resume_fit_score, d.resume_fit_score),
    resume_fit_reasoning = COALESCE(p.resume_fit_reasoning, d.resume_fit_reasoning),
    resume_skills_gap = COALESCE(p.resume_skills_gap, d.resume_skills_gap),
    resume_scored_at = COALESCE(p.resume_scored_at, d.resume_scored_at),
    resume_role_fit = COALESCE(p.resume_role_fit, d.resume_role_fit),
    resume_seniority_fit = COALESCE(p.resume_seniority_fit, d.resume_seniority_fit),
    resume_industry_fit = COALESCE(p.resume_industry_fit, d.resume_industry_fit),
    resume_skills_fit = COALESCE(p.resume_skills_fit, d.resume_skills_fit),
    resume_description_quality = COALESCE(p.resume_description_quality, d.resume_description_quality),
    resume_seniority_match = COALESCE(p.resume_seniority_match, d.resume_seniority_match),
    resume_salary_available = COALESCE(p.resume_salary_available, d.resume_salary_available),
    resume_scored_by = COALESCE(p.resume_scored_by, d.resume_scored_by),
    resume_likelihood_score = COALESCE(p.resume_likelihood_score, d.resume_likelihood_score),
    resume_energy_fit = COALESCE(p.resume_energy_fit, d.resume_energy_fit),
    resume_autonomy_fit = COALESCE(p.resume_autonomy_fit, d.resume_autonomy_fit),
    resume_sustainability_fit = COALESCE(p.resume_sustainability_fit, d.resume_sustainability_fit),
    is_applied = COALESCE(p.is_applied, false) OR COALESCE(d.is_applied, false),
    application_id = COALESCE(p.application_id, d.application_id),
    flagged_for_rescore = COALESCE(p.flagged_for_rescore, false) OR COALESCE(d.flagged_for_rescore, false),
    is_hidden = COALESCE(p.is_hidden, false) AND COALESCE(d.is_hidden, false),
    updated_at = now()
  FROM tmp_gh_alias_best_donor b
  JOIN public.jobs d
    ON d.id = b.donor_id
  WHERE p.id = b.primary_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'primary_rows_enriched', count(*) FROM updated;

-- Re-point dependent foreign keys
WITH deleted AS (
  DELETE FROM public.requirement_matches rm
  USING tmp_gh_alias_map m, public.requirement_matches existing
  WHERE rm.job_id = m.donor_id
    AND existing.job_id = m.primary_id
    AND existing.model = rm.model
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'requirement_matches_deleted_conflicts', count(*) FROM deleted;

WITH updated AS (
  UPDATE public.requirement_matches rm
  SET job_id = m.primary_id
  FROM tmp_gh_alias_map m
  WHERE rm.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'requirement_matches_repointed', count(*) FROM updated;

WITH deleted AS (
  DELETE FROM public.job_requirements jr
  USING tmp_gh_alias_map m, public.job_requirements existing
  WHERE jr.job_id = m.donor_id
    AND existing.job_id = m.primary_id
    AND existing.requirement_id = jr.requirement_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'job_requirements_deleted_conflicts', count(*) FROM deleted;

WITH updated AS (
  UPDATE public.job_requirements jr
  SET job_id = m.primary_id
  FROM tmp_gh_alias_map m
  WHERE jr.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'job_requirements_repointed', count(*) FROM updated;

WITH deleted AS (
  DELETE FROM public.job_sources js
  USING tmp_gh_alias_map m, public.job_sources existing
  WHERE js.job_id = m.donor_id
    AND existing.raw_job_id = js.raw_job_id
    AND existing.job_id = m.primary_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'job_sources_deleted_conflicts', count(*) FROM deleted;

WITH updated AS (
  UPDATE public.job_sources js
  SET job_id = m.primary_id
  FROM tmp_gh_alias_map m
  WHERE js.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'job_sources_repointed', count(*) FROM updated;

WITH updated AS (
  UPDATE public.applications a
  SET job_id = m.primary_id
  FROM tmp_gh_alias_map m
  WHERE a.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'applications_repointed', count(*) FROM updated;

WITH updated AS (
  UPDATE public.apply_queue aq
  SET job_id = m.primary_id
  FROM tmp_gh_alias_map m
  WHERE aq.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'apply_queue_repointed', count(*) FROM updated;

WITH updated AS (
  UPDATE public.dedupe_decisions dd
  SET matched_job_id = m.primary_id
  FROM tmp_gh_alias_map m
  WHERE dd.matched_job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'dedupe_decisions_repointed', count(*) FROM updated;

WITH updated AS (
  UPDATE public.job_feedback jf
  SET job_id = m.primary_id
  FROM tmp_gh_alias_map m
  WHERE jf.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'job_feedback_repointed', count(*) FROM updated;

WITH updated AS (
  UPDATE public.job_variants jv
  SET job_id = m.primary_id
  FROM tmp_gh_alias_map m
  WHERE jv.job_id = m.donor_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'job_variants_repointed', count(*) FROM updated;

WITH updated AS (
  UPDATE public.jobs j
  SET duplicate_of = m.primary_id,
      updated_at = now()
  FROM tmp_gh_alias_map m
  WHERE j.duplicate_of = m.donor_id
    AND j.duplicate_of IS DISTINCT FROM m.primary_id
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'jobs_duplicate_pointer_repointed', count(*) FROM updated;

-- Finalize primary + donor rows
WITH updated AS (
  UPDATE public.jobs p
  SET duplicate_of = NULL,
      updated_at = now()
  FROM (SELECT DISTINCT primary_id FROM tmp_gh_alias_map) m
  WHERE p.id = m.primary_id
    AND p.duplicate_of IS NOT NULL
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'primaries_cleared_duplicate_of', count(*) FROM updated;

WITH updated AS (
  UPDATE public.jobs d
  SET duplicate_of = m.primary_id,
      is_hidden = true,
      updated_at = now()
  FROM tmp_gh_alias_map m
  WHERE d.id = m.donor_id
    AND (
      d.duplicate_of IS DISTINCT FROM m.primary_id
      OR d.is_hidden IS DISTINCT FROM true
    )
  RETURNING 1
)
INSERT INTO tmp_gh_alias_counts(name, value)
SELECT 'donors_marked_hidden_duplicate', count(*) FROM updated;

-- Guardrail index: normalize Greenhouse host aliases before uniqueness check
CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_greenhouse_alias_canonical_unique
ON public.jobs (
  regexp_replace(
    canonical_url,
    '^https?://job-boards(\.eu)?\.greenhouse\.io',
    'https://boards.greenhouse.io',
    'i'
  )
)
WHERE canonical_url ~* '^https?://(job-boards(\.eu)?\.greenhouse\.io|boards\.greenhouse\.io)/';

INSERT INTO tmp_gh_alias_counts(name, value)
VALUES ('guardrail_index_created_or_exists', 1)
ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value;

SELECT name, value
FROM tmp_gh_alias_counts
ORDER BY name;

COMMIT;

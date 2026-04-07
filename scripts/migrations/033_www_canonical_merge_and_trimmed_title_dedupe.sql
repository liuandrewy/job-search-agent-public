-- Migration 033: Reconcile historical www/non-www canonical URLs and harden title dedupe lookup.
--
-- Goals:
-- 1) Backfill canonical_url host normalization (www -> non-www) for historical rows.
-- 2) Merge scoring/link artifacts from legacy www rows onto the non-www primary rows.
-- 3) Provide a trimmed/lowercased SQL lookup for title dedupe.

-- -----------------------------------------------------------------------------
-- A) Fast normalized title/company lookup for mark_title_duplicates
-- -----------------------------------------------------------------------------

CREATE INDEX IF NOT EXISTS idx_jobs_title_company_normalized
  ON public.jobs ((lower(btrim(title))), (lower(btrim(company_name))));

CREATE OR REPLACE FUNCTION public.find_jobs_by_normalized_title_company(
  p_title text,
  p_company text
)
RETURNS TABLE (
  id uuid,
  title text,
  company_name text,
  resume_fit_score integer,
  location_bucket text,
  is_hidden boolean,
  is_applied boolean,
  application_id uuid,
  first_seen_at timestamptz,
  duplicate_of uuid,
  description_full text
)
LANGUAGE sql
STABLE
AS $$
  SELECT
    j.id,
    j.title,
    j.company_name,
    j.resume_fit_score,
    j.location_bucket,
    j.is_hidden,
    j.is_applied,
    j.application_id,
    j.first_seen_at,
    j.duplicate_of,
    j.description_full
  FROM public.jobs j
  WHERE lower(btrim(j.title)) = lower(btrim(p_title))
    AND lower(btrim(j.company_name)) = lower(btrim(p_company));
$$;

-- -----------------------------------------------------------------------------
-- B) Backfill simple www -> non-www canonical URLs where no collision exists
-- -----------------------------------------------------------------------------

WITH www_rows AS (
  SELECT
    j.id,
    regexp_replace(j.canonical_url, '^(https?://)www\\.', '\\1', 'i') AS normalized_url
  FROM public.jobs j
  WHERE j.canonical_url ~* '^https?://www\\.'
),
updatable AS (
  SELECT w.id, w.normalized_url
  FROM www_rows w
  LEFT JOIN public.jobs existing
    ON existing.canonical_url = w.normalized_url
  WHERE existing.id IS NULL
)
UPDATE public.jobs j
SET canonical_url = u.normalized_url,
    updated_at = now()
FROM updatable u
WHERE j.id = u.id;

-- -----------------------------------------------------------------------------
-- C) Copy key scoring/application fields from best donor -> non-www primary
-- -----------------------------------------------------------------------------

WITH normalized AS (
  SELECT
    j.id,
    regexp_replace(j.canonical_url, '^(https?://)(www\\.)?', '\\1', 'i') AS normalized_url,
    (j.canonical_url ~* '^https?://www\\.') AS is_www,
    j.is_applied,
    j.application_id,
    j.resume_fit_score,
    j.is_hidden,
    j.first_seen_at
  FROM public.jobs j
),
ranked_non_www AS (
  SELECT
    n.normalized_url,
    n.id AS primary_id,
    row_number() OVER (
      PARTITION BY n.normalized_url
      ORDER BY
        CASE WHEN COALESCE(n.is_applied, false) OR n.application_id IS NOT NULL THEN 1 ELSE 0 END DESC,
        CASE WHEN n.resume_fit_score IS NOT NULL THEN 1 ELSE 0 END DESC,
        n.resume_fit_score DESC NULLS LAST,
        CASE WHEN COALESCE(n.is_hidden, false) THEN 0 ELSE 1 END DESC,
        n.first_seen_at ASC NULLS LAST,
        n.id
    ) AS rn
  FROM normalized n
  WHERE NOT n.is_www
),
primary_rows AS (
  SELECT normalized_url, primary_id
  FROM ranked_non_www
  WHERE rn = 1
),
map AS (
  SELECT
    p.normalized_url,
    p.primary_id,
    n.id AS donor_id
  FROM normalized n
  JOIN primary_rows p
    ON p.normalized_url = n.normalized_url
  WHERE n.is_www
    AND n.id <> p.primary_id
),
donor_rank AS (
  SELECT
    m.normalized_url,
    m.primary_id,
    m.donor_id,
    d.resume_fit_score,
    d.resume_fit_reasoning,
    d.resume_skills_gap,
    d.resume_scored_at,
    d.resume_role_fit,
    d.resume_seniority_fit,
    d.resume_industry_fit,
    d.resume_skills_fit,
    d.resume_energy_fit,
    d.resume_autonomy_fit,
    d.resume_sustainability_fit,
    d.resume_likelihood_score,
    d.resume_description_quality,
    d.resume_seniority_match,
    d.resume_salary_available,
    d.resume_scored_by,
    d.is_applied,
    d.application_id,
    d.flagged_for_rescore,
    d.is_hidden,
    d.description_full,
    d.enriched_at,
    d.notes,
    row_number() OVER (
      PARTITION BY m.primary_id
      ORDER BY
        CASE WHEN COALESCE(d.is_applied, false) OR d.application_id IS NOT NULL THEN 1 ELSE 0 END DESC,
        CASE WHEN d.resume_fit_score IS NOT NULL THEN 1 ELSE 0 END DESC,
        d.resume_fit_score DESC NULLS LAST,
        d.resume_scored_at DESC NULLS LAST,
        d.id
    ) AS rn
  FROM map m
  JOIN public.jobs d
    ON d.id = m.donor_id
),
best_donor AS (
  SELECT *
  FROM donor_rank
  WHERE rn = 1
),
donor_extrema AS (
  SELECT
    m.primary_id,
    min(d.first_seen_at) AS donor_min_first_seen_at,
    max(d.last_seen_at) AS donor_max_last_seen_at
  FROM map m
  JOIN public.jobs d
    ON d.id = m.donor_id
  GROUP BY m.primary_id
)
UPDATE public.jobs p
SET
  canonical_url = b.normalized_url,
  first_seen_at = CASE
    WHEN p.first_seen_at IS NULL THEN e.donor_min_first_seen_at
    WHEN e.donor_min_first_seen_at IS NULL THEN p.first_seen_at
    ELSE LEAST(p.first_seen_at, e.donor_min_first_seen_at)
  END,
  last_seen_at = CASE
    WHEN p.last_seen_at IS NULL THEN e.donor_max_last_seen_at
    WHEN e.donor_max_last_seen_at IS NULL THEN p.last_seen_at
    ELSE GREATEST(p.last_seen_at, e.donor_max_last_seen_at)
  END,
  resume_fit_score = COALESCE(p.resume_fit_score, b.resume_fit_score),
  resume_fit_reasoning = COALESCE(p.resume_fit_reasoning, b.resume_fit_reasoning),
  resume_skills_gap = COALESCE(p.resume_skills_gap, b.resume_skills_gap),
  resume_scored_at = COALESCE(p.resume_scored_at, b.resume_scored_at),
  resume_role_fit = COALESCE(p.resume_role_fit, b.resume_role_fit),
  resume_seniority_fit = COALESCE(p.resume_seniority_fit, b.resume_seniority_fit),
  resume_industry_fit = COALESCE(p.resume_industry_fit, b.resume_industry_fit),
  resume_skills_fit = COALESCE(p.resume_skills_fit, b.resume_skills_fit),
  resume_energy_fit = COALESCE(p.resume_energy_fit, b.resume_energy_fit),
  resume_autonomy_fit = COALESCE(p.resume_autonomy_fit, b.resume_autonomy_fit),
  resume_sustainability_fit = COALESCE(p.resume_sustainability_fit, b.resume_sustainability_fit),
  resume_likelihood_score = COALESCE(p.resume_likelihood_score, b.resume_likelihood_score),
  resume_description_quality = COALESCE(p.resume_description_quality, b.resume_description_quality),
  resume_seniority_match = COALESCE(p.resume_seniority_match, b.resume_seniority_match),
  resume_salary_available = COALESCE(p.resume_salary_available, b.resume_salary_available),
  resume_scored_by = COALESCE(p.resume_scored_by, b.resume_scored_by),
  description_full = COALESCE(p.description_full, b.description_full),
  enriched_at = COALESCE(p.enriched_at, b.enriched_at),
  notes = COALESCE(p.notes, b.notes),
  is_applied = COALESCE(p.is_applied, false) OR COALESCE(b.is_applied, false),
  application_id = COALESCE(p.application_id, b.application_id),
  flagged_for_rescore = COALESCE(p.flagged_for_rescore, false) OR COALESCE(b.flagged_for_rescore, false),
  is_hidden = COALESCE(p.is_hidden, false) AND COALESCE(b.is_hidden, false),
  updated_at = now()
FROM best_donor b
JOIN donor_extrema e
  ON e.primary_id = b.primary_id
WHERE p.id = b.primary_id;

-- -----------------------------------------------------------------------------
-- D) Re-point requirement_matches and job_sources to the primary rows
-- -----------------------------------------------------------------------------

WITH normalized AS (
  SELECT
    j.id,
    regexp_replace(j.canonical_url, '^(https?://)(www\\.)?', '\\1', 'i') AS normalized_url,
    (j.canonical_url ~* '^https?://www\\.') AS is_www
  FROM public.jobs j
),
ranked_non_www AS (
  SELECT
    n.normalized_url,
    n.id AS primary_id,
    row_number() OVER (PARTITION BY n.normalized_url ORDER BY n.id) AS rn
  FROM normalized n
  WHERE NOT n.is_www
),
primary_rows AS (
  SELECT normalized_url, primary_id
  FROM ranked_non_www
  WHERE rn = 1
),
map AS (
  SELECT
    p.primary_id,
    n.id AS donor_id
  FROM normalized n
  JOIN primary_rows p
    ON p.normalized_url = n.normalized_url
  WHERE n.is_www
    AND n.id <> p.primary_id
)
UPDATE public.requirement_matches rm
SET job_id = m.primary_id
FROM map m
WHERE rm.job_id = m.donor_id
  AND NOT EXISTS (
    SELECT 1
    FROM public.requirement_matches existing
    WHERE existing.job_id = m.primary_id
      AND existing.model = rm.model
  );

WITH normalized AS (
  SELECT
    j.id,
    regexp_replace(j.canonical_url, '^(https?://)(www\\.)?', '\\1', 'i') AS normalized_url,
    (j.canonical_url ~* '^https?://www\\.') AS is_www
  FROM public.jobs j
),
ranked_non_www AS (
  SELECT
    n.normalized_url,
    n.id AS primary_id,
    row_number() OVER (PARTITION BY n.normalized_url ORDER BY n.id) AS rn
  FROM normalized n
  WHERE NOT n.is_www
),
primary_rows AS (
  SELECT normalized_url, primary_id
  FROM ranked_non_www
  WHERE rn = 1
),
map AS (
  SELECT
    p.primary_id,
    n.id AS donor_id
  FROM normalized n
  JOIN primary_rows p
    ON p.normalized_url = n.normalized_url
  WHERE n.is_www
    AND n.id <> p.primary_id
)
UPDATE public.job_sources js
SET job_id = m.primary_id
FROM map m
WHERE js.job_id = m.donor_id
  AND NOT EXISTS (
    SELECT 1
    FROM public.job_sources existing
    WHERE existing.raw_job_id = js.raw_job_id
      AND existing.job_id = m.primary_id
  );

-- -----------------------------------------------------------------------------
-- E) Finalize duplicate pointers (primary visible, donor hidden duplicate)
-- -----------------------------------------------------------------------------

WITH normalized AS (
  SELECT
    j.id,
    regexp_replace(j.canonical_url, '^(https?://)(www\\.)?', '\\1', 'i') AS normalized_url,
    (j.canonical_url ~* '^https?://www\\.') AS is_www
  FROM public.jobs j
),
ranked_non_www AS (
  SELECT
    n.normalized_url,
    n.id AS primary_id,
    row_number() OVER (PARTITION BY n.normalized_url ORDER BY n.id) AS rn
  FROM normalized n
  WHERE NOT n.is_www
),
primary_rows AS (
  SELECT normalized_url, primary_id
  FROM ranked_non_www
  WHERE rn = 1
)
UPDATE public.jobs p
SET duplicate_of = NULL,
    updated_at = now()
FROM primary_rows pr
WHERE p.id = pr.primary_id
  AND p.duplicate_of IS NOT NULL;

WITH normalized AS (
  SELECT
    j.id,
    regexp_replace(j.canonical_url, '^(https?://)(www\\.)?', '\\1', 'i') AS normalized_url,
    (j.canonical_url ~* '^https?://www\\.') AS is_www
  FROM public.jobs j
),
ranked_non_www AS (
  SELECT
    n.normalized_url,
    n.id AS primary_id,
    row_number() OVER (PARTITION BY n.normalized_url ORDER BY n.id) AS rn
  FROM normalized n
  WHERE NOT n.is_www
),
primary_rows AS (
  SELECT normalized_url, primary_id
  FROM ranked_non_www
  WHERE rn = 1
),
map AS (
  SELECT
    p.primary_id,
    n.id AS donor_id
  FROM normalized n
  JOIN primary_rows p
    ON p.normalized_url = n.normalized_url
  WHERE n.is_www
    AND n.id <> p.primary_id
)
UPDATE public.jobs d
SET duplicate_of = m.primary_id,
    is_hidden = TRUE,
    updated_at = now()
FROM map m
WHERE d.id = m.donor_id
  AND (
    d.duplicate_of IS DISTINCT FROM m.primary_id
    OR d.is_hidden IS DISTINCT FROM TRUE
  );

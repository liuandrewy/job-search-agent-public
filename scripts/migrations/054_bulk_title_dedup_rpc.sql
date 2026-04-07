-- Migration 054: Bulk title dedup RPCs
-- Replaces ~7000 sequential RPC calls with 3 bulk operations
-- for Phase 5d (mark_title_duplicates) optimization.

-- RPC 1: Returns all non-duplicate jobs that share (title, company) with at least one other job.
-- Full-table scan filtered by duplicate_of IS NULL (not index-driven, but fast ~50-200ms).
CREATE OR REPLACE FUNCTION public.find_all_exact_title_duplicates()
RETURNS TABLE (
  id uuid, title text, company_name text, resume_fit_score integer,
  location_bucket text, is_hidden boolean, is_applied boolean,
  application_id uuid, first_seen_at timestamptz, duplicate_of uuid,
  description_full text, title_lower text, company_lower text
) LANGUAGE sql STABLE AS $$
  WITH dup_groups AS (
    SELECT lower(btrim(j.title)) AS t, lower(btrim(j.company_name)) AS c
    FROM public.jobs j WHERE j.duplicate_of IS NULL
    GROUP BY 1, 2 HAVING count(*) > 1
  )
  SELECT j.id, j.title, j.company_name, j.resume_fit_score, j.location_bucket,
         j.is_hidden, j.is_applied, j.application_id, j.first_seen_at,
         j.duplicate_of, j.description_full,
         lower(btrim(j.title)) AS title_lower, lower(btrim(j.company_name)) AS company_lower
  FROM public.jobs j
  INNER JOIN dup_groups dg ON lower(btrim(j.title)) = dg.t AND lower(btrim(j.company_name)) = dg.c
  WHERE j.duplicate_of IS NULL
  ORDER BY dg.c, dg.t, j.first_seen_at;
$$;

-- RPC 2: Batch set duplicate_of for multiple jobs in one call.
-- Accepts JSONB array of {id, duplicate_of, is_hidden}.
-- duplicate_of='' means set to NULL (clearing a stale pointer).
CREATE OR REPLACE FUNCTION public.batch_set_duplicate_of(p_updates jsonb)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
  updated_count integer := 0;
  rec jsonb;
BEGIN
  FOR rec IN SELECT * FROM jsonb_array_elements(p_updates) LOOP
    UPDATE public.jobs SET
      duplicate_of = CASE WHEN rec->>'duplicate_of' = '' THEN NULL ELSE (rec->>'duplicate_of')::uuid END,
      is_hidden = COALESCE((rec->>'is_hidden')::boolean, is_hidden),
      updated_at = now()
    WHERE id = (rec->>'id')::uuid
      AND (rec->>'duplicate_of' = '' OR id != (rec->>'duplicate_of')::uuid);
    updated_count := updated_count + 1;
  END LOOP;
  RETURN updated_count;
END; $$;

-- RPC 3: Bulk carry-forward fields from donor jobs to primary jobs.
-- Merges: COALESCE for nullable, GREATEST for scores (with conditional reasoning),
-- OR for booleans (is_hidden, is_applied, flagged_for_rescore), LEAST for timestamps.
-- is_hidden uses OR semantics — user hide intent is never lost.
CREATE OR REPLACE FUNCTION public.bulk_carry_forward_fields(p_pairs jsonb)
RETURNS integer LANGUAGE plpgsql AS $$
DECLARE
  updated_count integer := 0;
  pair jsonb;
  p_id uuid;
  d_id uuid;
BEGIN
  FOR pair IN SELECT * FROM jsonb_array_elements(p_pairs) LOOP
    p_id := (pair->>'primary_id')::uuid;
    d_id := (pair->>'donor_id')::uuid;

    UPDATE public.jobs p SET
      description_full     = COALESCE(p.description_full, d.description_full),
      enriched_at          = COALESCE(p.enriched_at, d.enriched_at),
      salary_min           = COALESCE(p.salary_min, d.salary_min),
      salary_max           = COALESCE(p.salary_max, d.salary_max),
      salary_text          = COALESCE(p.salary_text, d.salary_text),
      location_normalized  = COALESCE(p.location_normalized, d.location_normalized),
      location_bucket      = COALESCE(p.location_bucket, d.location_bucket),
      triage_verdict       = COALESCE(p.triage_verdict, d.triage_verdict),
      triage_fail_reason   = COALESCE(p.triage_fail_reason, d.triage_fail_reason),
      triage_run_at        = COALESCE(p.triage_run_at, d.triage_run_at),
      jd_requirements      = COALESCE(p.jd_requirements, d.jd_requirements),
      -- Score + reasoning carried atomically: take donor's if higher
      resume_fit_score     = GREATEST(COALESCE(p.resume_fit_score, 0), COALESCE(d.resume_fit_score, 0)),
      resume_fit_reasoning = CASE
        WHEN COALESCE(d.resume_fit_score, 0) > COALESCE(p.resume_fit_score, 0) THEN d.resume_fit_reasoning
        ELSE COALESCE(p.resume_fit_reasoning, d.resume_fit_reasoning)
      END,
      resume_scored_at     = CASE
        WHEN COALESCE(d.resume_fit_score, 0) > COALESCE(p.resume_fit_score, 0) THEN d.resume_scored_at
        ELSE COALESCE(p.resume_scored_at, d.resume_scored_at)
      END,
      -- Boolean OR: preserve user intent
      is_applied           = COALESCE(p.is_applied, false) OR COALESCE(d.is_applied, false),
      application_id       = COALESCE(p.application_id, d.application_id),
      flagged_for_rescore  = COALESCE(p.flagged_for_rescore, false) OR COALESCE(d.flagged_for_rescore, false),
      is_hidden            = COALESCE(p.is_hidden, false) OR COALESCE(d.is_hidden, false),
      -- Timestamps
      first_seen_at        = LEAST(p.first_seen_at, d.first_seen_at),
      updated_at           = now()
    FROM public.jobs d
    WHERE p.id = p_id AND d.id = d_id;

    updated_count := updated_count + 1;
  END LOOP;
  RETURN updated_count;
END; $$;

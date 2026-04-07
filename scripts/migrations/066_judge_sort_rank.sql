-- Migration 066: Sort match feed by judge verdict rank
-- Purpose: Phase 1 (first 300 jobs) should load best-judged jobs first so
-- Phase 2 items append at the bottom instead of popping in between.
-- Adds judge_sort_rank to the view and updates the RPC sort + cursor.

-- 1. Recreate view with judge_sort_rank column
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
  triage_verdict,
  COALESCE((SELECT CASE jr.verdict
    WHEN 'strong_fit' THEN 4
    WHEN 'good_fit' THEN 3
    WHEN 'marginal' THEN 2
    WHEN 'poor_fit' THEN 1
    ELSE 0 END
    FROM judge_reviews jr WHERE jr.job_id = jobs.id LIMIT 1), 0) AS judge_sort_rank
FROM jobs
WHERE is_hidden = false
  AND duplicate_of IS NULL
  AND location_bucket IS NOT NULL
  AND resume_fit_score IS NOT NULL
  AND passes_title_filter = true;

-- 2. Drop old 11-param overload before creating 12-param version
DROP FUNCTION IF EXISTS match_feed_page(text, int, text, text, boolean, text, int, timestamptz, uuid, timestamptz, int);

-- 3. Recreate RPC with judge_sort_rank in sort order + cursor
CREATE OR REPLACE FUNCTION match_feed_page(
  p_triage text DEFAULT 'PASS',
  p_min_score int DEFAULT NULL,
  p_location text DEFAULT NULL,
  p_track text DEFAULT NULL,
  p_title_only boolean DEFAULT NULL,
  p_company text DEFAULT NULL,
  p_cursor_score int DEFAULT NULL,
  p_cursor_ts timestamptz DEFAULT NULL,
  p_cursor_id uuid DEFAULT NULL,
  p_snapshot_ts timestamptz DEFAULT NULL,
  p_limit int DEFAULT 200,
  p_cursor_judge_rank int DEFAULT NULL
) RETURNS SETOF jobs_match_eligible_v1
LANGUAGE plpgsql STABLE
AS $$
DECLARE
  _sql text;
BEGIN
  _sql := 'SELECT * FROM jobs_match_eligible_v1 WHERE true';

  IF p_triage IS NOT NULL THEN
    _sql := _sql || format(' AND triage_verdict = %L', p_triage);
  END IF;
  IF p_min_score IS NOT NULL THEN
    _sql := _sql || format(' AND resume_fit_score >= %s', p_min_score);
  END IF;
  IF p_location IS NOT NULL THEN
    _sql := _sql || format(' AND location_bucket = %L', p_location);
  END IF;
  IF p_track IS NOT NULL THEN
    _sql := _sql || format(' AND search_track = %L', p_track);
  END IF;
  IF p_title_only IS NOT NULL THEN
    _sql := _sql || format(' AND passes_title_filter = %L', p_title_only);
  END IF;
  IF p_company IS NOT NULL THEN
    _sql := _sql || format(' AND company_name ILIKE %L', '%' || p_company || '%');
  END IF;
  IF p_snapshot_ts IS NOT NULL THEN
    _sql := _sql || format(' AND updated_at <= %L::timestamptz', p_snapshot_ts);
  END IF;

  -- Keyset cursor: use full 4-column ROW if judge_rank present, else legacy 3-column
  IF p_cursor_judge_rank IS NOT NULL THEN
    _sql := _sql || format(
      ' AND ROW(judge_sort_rank, resume_fit_score, updated_at, id) < ROW(%s, %s, %L::timestamptz, %L::uuid)',
      p_cursor_judge_rank, p_cursor_score, p_cursor_ts, p_cursor_id
    );
  ELSIF p_cursor_score IS NOT NULL THEN
    _sql := _sql || format(
      ' AND ROW(resume_fit_score, updated_at, id) < ROW(%s, %L::timestamptz, %L::uuid)',
      p_cursor_score, p_cursor_ts, p_cursor_id
    );
  END IF;

  _sql := _sql || ' ORDER BY judge_sort_rank DESC, resume_fit_score DESC, updated_at DESC, id DESC';
  _sql := _sql || format(' LIMIT %s', p_limit + 1);

  RETURN QUERY EXECUTE _sql;
END;
$$;

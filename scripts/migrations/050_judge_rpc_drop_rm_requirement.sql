-- Migration 050: Update eligible_judge_candidates RPC to not require requirement_matches.
--
-- The Kimi judge is blind — it only uses title, company_name, location, and
-- description_full. It does NOT need jd_requirements or requirement_matches data.
--
-- Previously, the RPC required a JOIN on requirement_matches and
-- jd_requirements IS NOT NULL, which blocked ~244 eligible jobs.
--
-- New behavior:
--   - When p_min_coverage > 0: only jobs whose best RM coverage >= threshold
--     are included (same as before, but jd_requirements filter removed).
--   - When p_min_coverage = 0 (default): ALL eligible jobs are included,
--     regardless of whether they have requirement_matches rows.
--   - coverage and model are NULL for jobs with no requirement_matches row.

CREATE OR REPLACE FUNCTION eligible_judge_candidates(
  p_min_coverage float DEFAULT 0,
  p_location_terms text[] DEFAULT NULL
)
RETURNS TABLE (
  job_id uuid,
  coverage float,
  model text
)
LANGUAGE sql
STABLE
AS $$
  WITH best_rm AS (
    -- Compute best coverage per job from requirement_matches (same formula as before)
    SELECT DISTINCT ON (rm.job_id)
      rm.job_id,
      rm.model,
      CASE WHEN (COALESCE(rm.strong_match_count, 0)
               + COALESCE(rm.match_count, 0)
               + COALESCE(rm.partial_count, 0)
               + COALESCE(rm.gap_count, 0)) > 0
        THEN GREATEST(0, LEAST(100, ROUND(
          (COALESCE(rm.strong_match_count, 0) * 1.0
         + COALESCE(rm.match_count, 0) * 0.75
         + COALESCE(rm.partial_count, 0) * 0.4)
          / (COALESCE(rm.strong_match_count, 0)
           + COALESCE(rm.match_count, 0)
           + COALESCE(rm.partial_count, 0)
           + COALESCE(rm.gap_count, 0)) * 100
        + CASE rm.industry_fit
            WHEN 'strong' THEN 5
            WHEN 'weak' THEN -20
            ELSE 0
          END
        )))
        ELSE NULL
      END AS adj_coverage
    FROM requirement_matches rm
    ORDER BY rm.job_id, (
      CASE WHEN (COALESCE(rm.strong_match_count, 0)
               + COALESCE(rm.match_count, 0)
               + COALESCE(rm.partial_count, 0)
               + COALESCE(rm.gap_count, 0)) > 0
        THEN GREATEST(0, LEAST(100, ROUND(
          (COALESCE(rm.strong_match_count, 0) * 1.0
         + COALESCE(rm.match_count, 0) * 0.75
         + COALESCE(rm.partial_count, 0) * 0.4)
          / (COALESCE(rm.strong_match_count, 0)
           + COALESCE(rm.match_count, 0)
           + COALESCE(rm.partial_count, 0)
           + COALESCE(rm.gap_count, 0)) * 100
        + CASE rm.industry_fit
            WHEN 'strong' THEN 5
            WHEN 'weak' THEN -20
            ELSE 0
          END
        )))
        ELSE NULL
      END
    ) DESC NULLS LAST
  )
  SELECT
    j.id AS job_id,
    brm.adj_coverage AS coverage,
    brm.model
  FROM jobs j
  LEFT JOIN best_rm brm ON brm.job_id = j.id
  WHERE j.passes_title_filter = true
    AND j.is_hidden = false
    AND j.duplicate_of IS NULL
    AND j.description_full IS NOT NULL
    AND j.triage_verdict = 'PASS'
    AND j.id NOT IN (SELECT jr.job_id FROM judge_reviews jr)
    -- When p_min_coverage > 0, require RM row meeting threshold.
    -- When p_min_coverage = 0, include all jobs (even those without RM rows).
    AND (p_min_coverage = 0 OR (brm.adj_coverage IS NOT NULL AND brm.adj_coverage >= p_min_coverage))
    AND (p_location_terms IS NULL OR EXISTS (
      SELECT 1 FROM unnest(p_location_terms) t
      WHERE lower(j.location) LIKE '%' || lower(t) || '%'
    ));
$$;

-- Migration 049: Update eligible_judge_candidates RPC to use triage_verdict
-- instead of resume_fit_score >= 7.
-- triage_verdict = 'PASS' means resume_fit_score >= 6 (set by DB trigger).

CREATE OR REPLACE FUNCTION eligible_judge_candidates(
  p_min_coverage float DEFAULT 70,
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
  WITH scored AS (
    SELECT
      rm.job_id,
      rm.model,
      -- Coverage formula must match compute_coverage_from_row() in kimi_judge.py:
      --   raw = (strong*1.0 + match*0.75 + partial*0.4) / total * 100
      --   adj = {strong: +5, moderate: 0, weak: -20}
      --   result = clamp(round(raw + adj), 0, 100)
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
  ),
  best_per_job AS (
    SELECT DISTINCT ON (s.job_id)
      s.job_id,
      s.model,
      s.adj_coverage
    FROM scored s
    WHERE s.adj_coverage IS NOT NULL
      AND s.adj_coverage >= p_min_coverage
    ORDER BY s.job_id, s.adj_coverage DESC
  )
  SELECT
    bp.job_id,
    bp.adj_coverage AS coverage,
    bp.model
  FROM best_per_job bp
  JOIN jobs j ON j.id = bp.job_id
  WHERE j.passes_title_filter = true
    AND j.is_hidden = false
    AND j.duplicate_of IS NULL
    AND j.description_full IS NOT NULL
    AND j.jd_requirements IS NOT NULL
    AND j.triage_verdict = 'PASS'
    AND bp.job_id NOT IN (SELECT jr.job_id FROM judge_reviews jr)
    AND (p_location_terms IS NULL OR EXISTS (
      SELECT 1 FROM unnest(p_location_terms) t
      WHERE lower(j.location) LIKE '%' || lower(t) || '%'
    ));
$$;

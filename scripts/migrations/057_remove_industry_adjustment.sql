-- Migration 057: Remove industry_fit adjustment from coverage computation.
--
-- Previously, coverage = raw + {strong: +5, moderate: 0, weak: -20}.
-- The -20% penalty for weak industry fit was too aggressive and distorted
-- rankings. Industry fit is still stored as metadata but no longer affects
-- the numeric coverage score.
--
-- Updates two RPCs:
--   1. get_coverage_map (used by Jobs page)
--   2. eligible_judge_candidates (used by Kimi judge)

-- 1. get_coverage_map: remove industry adjustment
CREATE OR REPLACE FUNCTION get_coverage_map(p_job_ids uuid[])
RETURNS TABLE(job_id uuid, coverage int) AS $$
  WITH ranked AS (
    SELECT rm.job_id, rm.strong_match_count, rm.match_count,
           rm.partial_count, rm.gap_count,
           ROW_NUMBER() OVER (
             PARTITION BY rm.job_id
             ORDER BY ARRAY_POSITION(
               ARRAY['opus','sonnet','kimi','sonnet-compact','haiku'],
               rm.model
             ) NULLS LAST
           ) AS rn
    FROM requirement_matches rm
    WHERE rm.job_id = ANY(p_job_ids)
  )
  SELECT r.job_id,
    GREATEST(0, LEAST(100, ROUND(
      (r.strong_match_count * 1.0 + r.match_count * 0.75 + r.partial_count * 0.4)
      / NULLIF(r.strong_match_count + r.match_count + r.partial_count + r.gap_count, 0) * 100
    )))::int AS coverage
  FROM ranked r
  WHERE r.rn = 1
$$ LANGUAGE sql STABLE;

-- 2. eligible_judge_candidates: remove industry adjustment from coverage calc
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
    AND (p_min_coverage = 0 OR (brm.adj_coverage IS NOT NULL AND brm.adj_coverage >= p_min_coverage))
    AND (p_location_terms IS NULL OR EXISTS (
      SELECT 1 FROM unnest(p_location_terms) t
      WHERE lower(j.location) LIKE '%' || lower(t) || '%'
    ));
$$;

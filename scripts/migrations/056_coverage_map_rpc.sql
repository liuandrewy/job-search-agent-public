-- Coverage Map RPC: returns one coverage score per job, picking the best model
-- Replaces 5 sequential chunked queries on the Jobs page with a single RPC call
-- Model preference: opus > sonnet > kimi > sonnet-compact > haiku

CREATE OR REPLACE FUNCTION get_coverage_map(p_job_ids uuid[])
RETURNS TABLE(job_id uuid, coverage int) AS $$
  WITH ranked AS (
    SELECT rm.job_id, rm.strong_match_count, rm.match_count,
           rm.partial_count, rm.gap_count, rm.industry_fit,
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
      + CASE r.industry_fit WHEN 'strong' THEN 5 WHEN 'weak' THEN -20 ELSE 0 END
    )))::int AS coverage
  FROM ranked r
  WHERE r.rn = 1
$$ LANGUAGE sql STABLE;

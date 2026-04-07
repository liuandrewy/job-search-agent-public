-- Server-side RPC for the pipeline sankey page.
-- Replaces two broken client queries that hit the 1000-row PostgREST default limit.
-- Returns source counts and bucket×verdict cross-tab in a single pass.
CREATE OR REPLACE FUNCTION get_pipeline_sankey_data()
RETURNS JSON
LANGUAGE sql
STABLE
AS $$
  SELECT json_build_object(
    -- ── Funnel basics (same as get_funnel_stats) ──
    'total', count(*),
    'hidden', count(*) FILTER (WHERE is_hidden = true),
    'no_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NULL),
    'has_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL),
    'fails_title', count(*) FILTER (
      WHERE is_hidden = false AND location_bucket IS NOT NULL AND passes_title_filter = false
    ),

    -- ── Source counts (visible only) ──
    'sources', (
      SELECT COALESCE(json_object_agg(src, cnt), '{}'::json)
      FROM (
        SELECT COALESCE(source, 'unknown') AS src, count(*) AS cnt
        FROM jobs
        WHERE is_hidden = false
        GROUP BY COALESCE(source, 'unknown')
      ) s
    ),

    -- ── Bucket × verdict cross-tab ──
    -- One row per (bucket, verdict) via LEFT JOIN LATERAL to get first review
    'bucket_verdicts', (
      SELECT COALESCE(json_object_agg(bucket, verdict_obj), '{}'::json)
      FROM (
        SELECT
          j.location_bucket AS bucket,
          json_build_object(
            'total',       count(*),
            'strong_fit',  count(*) FILTER (WHERE v.verdict = 'strong_fit'),
            'good_fit',    count(*) FILTER (WHERE v.verdict = 'good_fit'),
            'marginal',    count(*) FILTER (WHERE v.verdict = 'marginal'),
            'poor_fit',    count(*) FILTER (WHERE v.verdict = 'poor_fit'),
            'unreviewed',  count(*) FILTER (WHERE v.verdict IS NULL)
          ) AS verdict_obj
        FROM jobs j
        LEFT JOIN LATERAL (
          SELECT jr.verdict
          FROM judge_reviews jr
          WHERE jr.job_id = j.id
          ORDER BY jr.created_at DESC
          LIMIT 1
        ) v ON true
        WHERE j.is_hidden = false
          AND j.location_bucket IS NOT NULL
          AND COALESCE(j.passes_title_filter, true)
        GROUP BY j.location_bucket
      ) bv
    )
  )
  FROM jobs;
$$;

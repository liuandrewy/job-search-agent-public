CREATE OR REPLACE FUNCTION get_funnel_stats()
RETURNS JSON
LANGUAGE sql
STABLE
AS $$
  SELECT (
    jsonb_build_object(
      'total', count(*),
      'hidden', count(*) FILTER (WHERE is_hidden = true),
      'no_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NULL),
      'has_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL),
      'title_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND passes_title_filter = false),
      'title_passed', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true)),
      'no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
      'pending_enrichment', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
      'has_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL),
      'unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
      'scored_1_5', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
      'scored_6', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
      'scored_7_8', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
      'scored_9_10', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
      'au_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND passes_title_filter = false),
      'au_no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
      'au_pending', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
      'au_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
      'au_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
      'au_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
      'au_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
      'au_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10)
    )
    || jsonb_build_object(
      'rm_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND passes_title_filter = false),
      'rm_no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
      'rm_pending', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
      'rm_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
      'rm_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
      'rm_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
      'rm_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
      'rm_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
      'sf_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND passes_title_filter = false),
      'sf_no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
      'sf_pending', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
      'sf_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
      'sf_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
      'sf_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
      'sf_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
      'sf_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10)
    )
    || jsonb_build_object(
      'se_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND passes_title_filter = false),
      'se_no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
      'se_pending', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
      'se_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
      'se_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
      'se_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
      'se_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
      'se_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
      'au_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin' AND COALESCE(passes_title_filter, true)),
      'rm_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'remote' AND COALESCE(passes_title_filter, true)),
      'sf_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true)),
      'se_total', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'seattle' AND COALESCE(passes_title_filter, true))
    )
    || jsonb_build_object(
      'au_strong', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'austin' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'strong_fit'),
      'au_good', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'austin' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'good_fit'),
      'au_marginal', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'austin' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'marginal'),
      'au_poor', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'austin' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'poor_fit'),
      'au_unreviewed', (SELECT count(*) FROM jobs j WHERE j.is_hidden = false AND j.location_bucket = 'austin' AND COALESCE(j.passes_title_filter, true) AND NOT EXISTS (SELECT 1 FROM judge_reviews jr WHERE jr.job_id = j.id)),
      'rm_strong', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'remote' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'strong_fit'),
      'rm_good', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'remote' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'good_fit'),
      'rm_marginal', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'remote' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'marginal'),
      'rm_poor', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'remote' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'poor_fit'),
      'rm_unreviewed', (SELECT count(*) FROM jobs j WHERE j.is_hidden = false AND j.location_bucket = 'remote' AND COALESCE(j.passes_title_filter, true) AND NOT EXISTS (SELECT 1 FROM judge_reviews jr WHERE jr.job_id = j.id))
    )
    || jsonb_build_object(
      'sf_strong', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'sf_ny' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'strong_fit'),
      'sf_good', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'sf_ny' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'good_fit'),
      'sf_marginal', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'sf_ny' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'marginal'),
      'sf_poor', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'sf_ny' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'poor_fit'),
      'sf_unreviewed', (SELECT count(*) FROM jobs j WHERE j.is_hidden = false AND j.location_bucket = 'sf_ny' AND COALESCE(j.passes_title_filter, true) AND NOT EXISTS (SELECT 1 FROM judge_reviews jr WHERE jr.job_id = j.id)),
      'se_strong', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'seattle' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'strong_fit'),
      'se_good', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'seattle' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'good_fit'),
      'se_marginal', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'seattle' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'marginal'),
      'se_poor', (SELECT count(*) FROM jobs j JOIN judge_reviews jr ON jr.job_id = j.id WHERE j.is_hidden = false AND j.location_bucket = 'seattle' AND COALESCE(j.passes_title_filter, true) AND jr.verdict = 'poor_fit'),
      'se_unreviewed', (SELECT count(*) FROM jobs j WHERE j.is_hidden = false AND j.location_bucket = 'seattle' AND COALESCE(j.passes_title_filter, true) AND NOT EXISTS (SELECT 1 FROM judge_reviews jr WHERE jr.job_id = j.id))
    )
  )::json
  FROM jobs;
$$;

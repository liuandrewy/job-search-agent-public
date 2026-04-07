-- Single-pass function to compute all funnel distribution stats.
-- Replaces 19+ parallel count queries that were timing out.
CREATE OR REPLACE FUNCTION get_funnel_stats()
RETURNS JSON
LANGUAGE sql
STABLE
AS $$
  SELECT json_build_object(
    'total', count(*),
    'hidden', count(*) FILTER (WHERE is_hidden = true),
    'no_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NULL),
    'has_location', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL),
    'fails_title', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND passes_title_filter = false),
    'no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
    'pending_enrichment', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
    'unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
    'scored_1_5', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
    'scored_6', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
    'scored_7_8', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
    'scored_9_10', count(*) FILTER (WHERE is_hidden = false AND location_bucket IS NOT NULL AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
    -- Austin/Remote
    'ar_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin_remote' AND passes_title_filter = false),
    'ar_no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin_remote' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
    'ar_pending', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin_remote' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
    'ar_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin_remote' AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
    'ar_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin_remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
    'ar_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin_remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
    'ar_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin_remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
    'ar_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'austin_remote' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10),
    -- SF/NY
    'sf_filtered', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND passes_title_filter = false),
    'sf_no_desc', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NULL),
    'sf_pending', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND description_full IS NULL AND description_snippet IS NOT NULL),
    'sf_unscored', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND description_full IS NOT NULL AND resume_fit_score IS NULL),
    'sf_s15', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 1 AND 5),
    'sf_s6', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score = 6),
    'sf_s78', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 7 AND 8),
    'sf_s910', count(*) FILTER (WHERE is_hidden = false AND location_bucket = 'sf_ny' AND COALESCE(passes_title_filter, true) AND resume_fit_score BETWEEN 9 AND 10)
  )
  FROM jobs;
$$;

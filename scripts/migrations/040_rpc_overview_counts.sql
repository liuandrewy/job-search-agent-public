-- Replace 11 parallel COUNT queries from resume-match page with a single RPC call.
-- Each key matches the PostgREST filters used in dashboard/src/app/resume-match/page.tsx.
--
-- cnt() = supabase.from('jobs').select('*', { count: 'exact', head: true })
-- vis() = cnt().eq('is_hidden', false).not('location_bucket', 'is', null).is('duplicate_of', null)

CREATE OR REPLACE FUNCTION get_overview_counts()
RETURNS json
LANGUAGE sql
STABLE
AS $$
  SELECT json_build_object(
    'hidden',
      (SELECT count(*) FROM jobs WHERE is_hidden = true),
    'no_location',
      (SELECT count(*) FROM jobs WHERE is_hidden = false AND location_bucket IS NULL),
    'no_desc',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score IS NULL AND description_full IS NULL AND description_snippet IS NULL),
    'pending_enrichment',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score IS NULL AND description_full IS NULL AND description_snippet IS NOT NULL),
    'unscored',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score IS NULL AND description_full IS NOT NULL),
    'triage_target',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score IS NULL AND description_full IS NOT NULL
         AND passes_title_filter = true),
    'score_1_2',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score >= 1 AND resume_fit_score <= 2),
    'score_3_4',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score >= 3 AND resume_fit_score <= 4),
    'score_5_6',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score >= 5 AND resume_fit_score <= 6),
    'score_7_8',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score >= 7 AND resume_fit_score <= 8),
    'score_9_10',
      (SELECT count(*) FROM jobs
       WHERE is_hidden = false AND location_bucket IS NOT NULL AND duplicate_of IS NULL
         AND resume_fit_score >= 9 AND resume_fit_score <= 10)
  );
$$;

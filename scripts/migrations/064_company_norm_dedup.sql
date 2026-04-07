-- Migration 064: Normalize company names in dedup to catch cross-source duplicates
-- Problem: "Realtor.com" (BuiltIn) and "Realtor.com Careers" (Greenhouse) were not
-- matched because dedup grouped by raw company_name. This adds a SQL normalization
-- function and updates the exact-title-dedup RPC to use it.

-- Step 1: SQL equivalent of Python normalize_company_for_dedup()
CREATE OR REPLACE FUNCTION public.normalize_company_for_dedup(company_name text)
RETURNS text
LANGUAGE sql
IMMUTABLE
AS $$
  SELECT COALESCE(
    -- Strip suffixes, punctuation, spaces; then check alias map
    CASE regexp_replace(
           regexp_replace(
             regexp_replace(
               lower(btrim(COALESCE(company_name, ''))),
               '\m(inc\.?|llc|ltd\.?|corp\.?|corporation|co\.?|company|technologies|technology|industries|labs|software|holdings|group|careers|jobs|hiring)\M',
               '', 'gi'
             ),
             '[^a-z0-9]', '', 'g'  -- strip non-alphanum
           ),
           '\s+', '', 'g'  -- collapse spaces (redundant after above but safe)
         )
      WHEN 'gomotive' THEN 'motive'
      WHEN 'doordashusa' THEN 'doordash'
      WHEN 'crusoeenergy' THEN 'crusoe'
      WHEN 'commureathelas' THEN 'commure'
      WHEN 'realtorcomcareers' THEN 'realtorcom'
      WHEN 'happyrobotai' THEN 'happyrobot'
      WHEN 'andurilindustries' THEN 'anduril'
      WHEN 'worldlabs' THEN 'world'
      ELSE regexp_replace(
             regexp_replace(
               regexp_replace(
                 lower(btrim(COALESCE(company_name, ''))),
                 '\m(inc\.?|llc|ltd\.?|corp\.?|corporation|co\.?|company|technologies|technology|industries|labs|software|holdings|group|careers|jobs|hiring)\M',
                 '', 'gi'
               ),
               '[^a-z0-9]', '', 'g'
             ),
             '\s+', '', 'g'
           )
    END,
    ''
  );
$$;

-- Step 2: Update the exact-title-dedup RPC to group by normalized company
CREATE OR REPLACE FUNCTION public.find_all_exact_title_duplicates()
RETURNS TABLE(
  id uuid, title text, company_name text,
  resume_fit_score integer, location_bucket text,
  is_hidden boolean, is_applied boolean, application_id uuid,
  first_seen_at timestamptz, duplicate_of uuid, description_full text,
  title_lower text, company_lower text
)
LANGUAGE sql STABLE
AS $$
  WITH dup_groups AS (
    SELECT lower(btrim(j.title)) AS t,
           normalize_company_for_dedup(j.company_name) AS c
    FROM public.jobs j
    WHERE j.duplicate_of IS NULL
    GROUP BY 1, 2
    HAVING count(*) > 1
  )
  SELECT j.id, j.title, j.company_name, j.resume_fit_score, j.location_bucket,
         j.is_hidden, j.is_applied, j.application_id, j.first_seen_at,
         j.duplicate_of, j.description_full,
         lower(btrim(j.title)) AS title_lower,
         normalize_company_for_dedup(j.company_name) AS company_lower
  FROM public.jobs j
  INNER JOIN dup_groups dg
    ON lower(btrim(j.title)) = dg.t
   AND normalize_company_for_dedup(j.company_name) = dg.c
  WHERE j.duplicate_of IS NULL
  ORDER BY dg.c, dg.t, j.first_seen_at;
$$;

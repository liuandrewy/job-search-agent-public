-- Migration 065: Add SonarSource → Sonar company alias
-- "Sonar" (applications/CRM) and "SonarSource" (JD match) are the same company.

CREATE OR REPLACE FUNCTION public.normalize_company_for_dedup(company_name text)
RETURNS text
LANGUAGE sql
IMMUTABLE
AS $$
  SELECT COALESCE(
    CASE regexp_replace(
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
      WHEN 'gomotive' THEN 'motive'
      WHEN 'doordashusa' THEN 'doordash'
      WHEN 'crusoeenergy' THEN 'crusoe'
      WHEN 'commureathelas' THEN 'commure'
      WHEN 'realtorcomcareers' THEN 'realtorcom'
      WHEN 'happyrobotai' THEN 'happyrobot'
      WHEN 'andurilindustries' THEN 'anduril'
      WHEN 'worldlabs' THEN 'world'
      WHEN 'sonarsource' THEN 'sonar'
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

-- Ambiguous NULL-bucket locations:
-- "remote-like" strings that also mention a conflicting non-target city.
-- These usually need manual triage.

WITH base AS (
  SELECT
    id,
    title,
    company_name,
    source,
    location,
    canonical_url,
    updated_at,
    lower(coalesce(location, '')) AS loc_l
  FROM jobs
  WHERE location_bucket IS NULL
    AND location IS NOT NULL
),
flags AS (
  SELECT
    *,
    (loc_l ~ '(remote|work from home|distributed|anywhere|\\bwfh\\b|remote ok|remote\\s*/|/\\s*remote)') AS has_remote_signal,
    (loc_l ~ '(chicago|seattle|denver|boston|los angeles|miami|atlanta|portland|dallas|houston|san antonio|philadelphia|washington dc|detroit|minneapolis|charlotte|nashville|phoenix|san diego|raleigh|pittsburgh|columbus|indianapolis|salt lake city)') AS has_conflicting_city,
    (loc_l ~ '(canada|uk|united kingdom|germany|europe|india|apac|emea|latam|brazil|mexico|australia|japan|singapore|ireland|netherlands|france|spain|italy|poland|portugal|sweden|denmark|norway|finland|austria|switzerland|belgium|czech|romania|israel|china|korea|philippines|vietnam|thailand|malaysia|indonesia|new zealand|south africa|argentina|chile|colombia|peru|costa rica)') AS has_non_us
  FROM base
)
SELECT
  id,
  title,
  company_name,
  source,
  location,
  canonical_url,
  updated_at
FROM flags
WHERE has_remote_signal
  AND has_conflicting_city
  AND NOT has_non_us
ORDER BY updated_at DESC;

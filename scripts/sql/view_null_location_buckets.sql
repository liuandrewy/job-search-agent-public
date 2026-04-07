-- View all jobs where location_bucket is NULL
-- Run in Supabase SQL editor.

-- 1) Full detailed list (newest first)
SELECT
  id,
  title,
  company_name,
  location,
  location_normalized,
  source,
  canonical_url,
  updated_at,
  created_at
FROM jobs
WHERE location_bucket IS NULL
ORDER BY updated_at DESC;

-- 2) Count by source (helps prioritize cleanup)
SELECT
  source,
  COUNT(*) AS null_bucket_count
FROM jobs
WHERE location_bucket IS NULL
GROUP BY source
ORDER BY null_bucket_count DESC, source;

-- 3) Distinct location strings by frequency (top 200)
SELECT
  location,
  COUNT(*) AS cnt
FROM jobs
WHERE location_bucket IS NULL
  AND location IS NOT NULL
GROUP BY location
ORDER BY cnt DESC, location
LIMIT 200;

-- 4) Quick review queue: likely remote strings still null
SELECT
  id,
  title,
  company_name,
  location,
  source,
  canonical_url,
  updated_at
FROM jobs
WHERE location_bucket IS NULL
  AND location IS NOT NULL
  AND lower(location) ~ '(remote|work from home|distributed|anywhere|u\\.?s\\.?|usa|united states)'
ORDER BY updated_at DESC;

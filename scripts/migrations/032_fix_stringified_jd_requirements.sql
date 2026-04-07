-- 032_fix_stringified_jd_requirements.sql
-- Purpose:
--   Normalize legacy jobs.jd_requirements values that were stored as JSON strings
--   (for example, a string that itself contains a JSON array).
--
-- Safety:
--   - Only touches rows where jd_requirements is a JSON string.
--   - Only converts strings that are valid JSONB and parse to arrays.

WITH candidates AS (
  SELECT
    id,
    (jd_requirements #>> '{}') AS req_text
  FROM jobs
  WHERE jsonb_typeof(jd_requirements) = 'string'
),
parseable AS (
  SELECT
    id,
    req_text::jsonb AS req_json
  FROM candidates
  WHERE pg_input_is_valid(req_text, 'jsonb'::regtype)
)
UPDATE jobs j
SET jd_requirements = p.req_json
FROM parseable p
WHERE j.id = p.id
  AND jsonb_typeof(p.req_json) = 'array';

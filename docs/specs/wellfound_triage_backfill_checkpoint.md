# Wellfound Triage Backfill Checkpoint

Date: 2026-03-12

## Goal

Make Wellfound jobs eligible for Opus triage by ensuring the Wellfound ingest path writes the same triage-gating fields as other sources, and verify the historical backfill path works.

## Code Changes Already Made

- `dashboard/src/lib/job-filters.ts`
  - Added `classifyJobForStorage()` shared helper for `passes_title_filter`, `location_bucket`, `search_track`, and `role_tier`.
- `dashboard/src/lib/wellfound-classification.ts`
  - Extracted the historical backfill into a shared helper that can be called by the route and by a direct canary test.
- `dashboard/src/app/api/wellfound/run/route.ts`
  - Wellfound upserts now persist the triage-gating fields.
  - Historical backfill now uses the shared helper and still runs even when the scrape returns 0 jobs.
- `dashboard/scripts/test_wellfound_backfill.mjs`
  - Added a deterministic canary script that nulls and restores a hidden Wellfound row using the shared helper.
- `STATUS.md`
  - Added a 2026-03-12 workstream entry for the Wellfound triage eligibility fix.

## Verified

- `npm run build` passed in `dashboard/`.
- One-off DB backfill was run for existing Wellfound rows.
  - Updated rows: 815
  - `location_bucket` filled on 275 rows
  - `search_track` filled on 606 rows
- Supabase check after backfill:
  - Wellfound rows matching the Opus triage selector increased from 0 to 51.
- Safety check:
  - Hidden canary row `578fcd56-06ef-46f8-aa7d-abec1252c5fc` is currently restored to:
    - `role_tier = primary`
    - `passes_title_filter = true`
    - `location_bucket = austin_remote`
    - `search_track = strategy_ops`
- Direct canary validation:
  - `node --experimental-strip-types scripts/test_wellfound_backfill.mjs` passed.
  - The script nulled and restored all 4 historical classification fields on the hidden canary row using the shared helper.

## Resolved

- The original route-level canary approach was abandoned because `/api/wellfound/run` performs a full scrape before reaching the historical backfill and can short-circuit on 0 jobs.
- The fix was to extract the historical backfill into a shared helper and call that helper from the route.
- The route now also runs the historical backfill on the 0-job scrape path, so the earlier early-return gap is closed.

## Future Use

- Re-run the canary with:

```bash
cd dashboard
node --experimental-strip-types scripts/test_wellfound_backfill.mjs
```

- Use the same script with a custom row id:

```bash
cd dashboard
node --experimental-strip-types scripts/test_wellfound_backfill.mjs <job-id>
```

## Useful Verification Queries

Current prompt-eligible Wellfound count:

```sql
select count(*) as prompt_eligible
from jobs
where source = 'wellfound'
  and resume_fit_score is null
  and is_hidden = false
  and duplicate_of is null
  and location_bucket is not null
  and passes_title_filter = true;
```

Canary row check:

```sql
select id, role_tier, passes_title_filter, location_bucket, search_track
from jobs
where id = '578fcd56-06ef-46f8-aa7d-abec1252c5fc';
```

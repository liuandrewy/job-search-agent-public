# Analytics Spec Review: Implementation Annotations

**Reviewer:** Claude Code
**Date:** 2026-02-05
**Codebase commit:** d246293 (master)

This document annotates `analytics_spec.md` with findings from a line-by-line review of the actual codebase. Each section maps to the original spec section number.

---

## Critical Findings Summary

1. **`job_sources` table schema is completely different from what the spec assumes** (Section 3.2)
2. **`jobs` table has no `is_active` or `is_seen` columns** - multiple SQL queries in the spec will fail (Sections 5.1, 5.2, 6.2)
3. **Recharts is NOT installed** in the dashboard (Section 9)
4. **Six discovery sources are missing from the spec** - Indeed, BuiltIn, Wellfound, Workday, YC Discovery (Section 4.1)
5. **Fit categories are lowercase in DB** (`high`, not `HIGH_FIT`) - SQL queries use wrong values (Sections 5.1, 6.2)
6. **Filter funnel stages don't match actual code** - there's no "seniority" filter; it's title exclusion + title inclusion (Section 4.3)

---

### Section 2: Design Decisions

**Current state:** The spec states "Populate `job_sources` (the table that exists but is never written to)." The method `link_raw_to_canonical()` exists in `src/storage/supabase_client.py:314-325` but is indeed never called from `main.py`.

**Gap:** Correct that `job_sources` is unused, but see Section 3.2 for the schema mismatch.

**Gotchas:** None.

---

### Section 3.1: New Column `pipeline_runs.source_stats`

**Current state:** The `pipeline_runs` table schema (`scripts/schema.sql:33-43`) has these columns:
```
id, status, started_at, completed_at, jobs_discovered, jobs_new, jobs_scored, error_message, created_at
```
No `source_stats` column exists. The `complete_pipeline_run()` method (`src/storage/supabase_client.py:64-78`) writes:
```python
'jobs_discovered': stats.get('jobs_discovered', 0),
'jobs_new': stats.get('jobs_new', 0),
'jobs_scored': stats.get('jobs_scored', 0)
```

**Gap:** Adding the JSONB column is straightforward. The migration SQL in the spec is correct.

**Gotchas:** The pipeline's `stats` dict (`src/main.py:83-93`) never populates `jobs_new` - it has `jobs_ingested` instead. So `jobs_new` is always 0 in the DB today. When adding `source_stats`, also fix this mapping: `stats['jobs_new'] = stats['jobs_ingested']` before calling `complete_pipeline_run()`.

**Suggestion:** Add `source_stats` to the `complete_pipeline_run()` call as a separate field rather than trying to stuff it into the existing `stats` dict. Keep them decoupled:
```python
def complete_pipeline_run(self, run_id, stats, source_stats=None):
```

---

### Section 3.2: Populate `job_sources` Table

**Current state:** The actual `job_sources` table schema (`scripts/schema.sql:135-143`) is:
```sql
CREATE TABLE IF NOT EXISTS job_sources (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    raw_job_id UUID NOT NULL REFERENCES raw_jobs(id) ON DELETE CASCADE,
    job_id UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT unique_raw_to_canonical UNIQUE (raw_job_id, job_id)
);
```

The existing `link_raw_to_canonical()` method (`supabase_client.py:314-325`) inserts `raw_job_id` and `job_id`.

**Gap:** MAJOR MISMATCH. The spec assumes `job_sources` has columns `(job_id, source, source_url, discovered_at)` with a unique constraint on `(job_id, source)`. The actual table has `(raw_job_id, job_id)` with unique on `(raw_job_id, job_id)`.

**Gotchas:** The spec's proposed SQL:
```sql
INSERT INTO job_sources (job_id, source, source_url, discovered_at)
```
...will fail because those columns don't exist. Similarly, the unique constraint:
```sql
ALTER TABLE job_sources ADD CONSTRAINT uq_job_source UNIQUE(job_id, source);
```
...references a `source` column that doesn't exist.

**Suggestion:** Two options:

**Option A (recommended): Use the table as-is.** The `raw_job_id` → `job_id` link already captures cross-source coverage because `raw_jobs` has a `source` column. Source breakdown queries become:
```sql
SELECT rj.source, count(DISTINCT js.job_id)
FROM job_sources js
JOIN raw_jobs rj ON rj.id = js.raw_job_id
JOIN jobs j ON j.id = js.job_id
WHERE j.is_hidden = false
GROUP BY rj.source;
```
This avoids any schema migration and uses the table as designed.

**Option B: Alter the table.** Add `source` and `source_url` columns, drop the `raw_job_id` FK, and restructure. This is more invasive and risks breaking the FK to `raw_jobs`.

Option A is cleaner because the `raw_jobs` table already stores source, apply_url, and timestamp per job per run - the `job_sources` link table just needs to bridge them.

---

### Section 3.3: New Indexes

**Current state:** These indexes already exist (`scripts/schema.sql:146-147`):
```sql
CREATE INDEX IF NOT EXISTS idx_job_sources_job_id ON job_sources(job_id);
CREATE INDEX IF NOT EXISTS idx_job_sources_raw_job_id ON job_sources(raw_job_id);
```
And `raw_jobs` already has (`schema.sql:73`):
```sql
CREATE INDEX IF NOT EXISTS idx_raw_jobs_source ON raw_jobs(source);
```

**Gap:** All three proposed indexes already exist.

**Gotchas:** None. The spec's migration SQL for indexes is redundant but harmless (`IF NOT EXISTS`).

---

### Section 4.1: Per-Source Counters in `main.py`

**Current state:** `main.py:106` uses a flat list:
```python
all_jobs = []
```
Extended per source with `all_jobs.extend(pse_jobs)`, `all_jobs.extend(jobs)`, etc. No per-source attribution is tracked.

The spec's "Before (current)" comment is accurate - it IS a flat list with no attribution.

**Gap:** Replacing `all_jobs` with `source_results` dict is the right approach.

**Gotchas:** The spec only accounts for 4 sources: `google_pse`, `greenhouse_api`, `lever_api`, `ashby_api`. The actual pipeline has **9 sources** as discovered from the code:

| Source Name (in code) | File | Line |
|---|---|---|
| `google_pse` | `src/discovery/google_pse.py` | 127 |
| `greenhouse_api` | `src/discovery/greenhouse.py` | 110 |
| `lever_api` | `src/discovery/lever.py` | 128 |
| `ashby_api` | `src/discovery/ashby.py` | 238 |
| `builtin` | `src/discovery/builtin.py` | 177 |
| `indeed` | `src/discovery/indeed.py` | 343 |
| `wellfound` | `src/discovery/wellfound.py` | 367 |
| `workday_api` | `src/discovery/workday.py` | 180 |
| `yc_discovered` | `src/discovery/yc_companies.py` | 326 |

Note: `yc_discovered` is a company-discovery source, not a job source. But `builtin`, `indeed`, `wellfound`, and `workday_api` all produce jobs that go into `all_jobs`.

**Suggestion:** The `source_results` dict should be dynamic, not hardcoded. Build it from whatever sources actually run:
```python
source_results = defaultdict(lambda: {'jobs': [], 'errors': 0})
```
Also update the Source Color Map (Section 10) to include `builtin`, `indeed`, `wellfound`.

Additionally, the ATS sources (greenhouse, lever, ashby) iterate per-company in a loop (`main.py:130-138`), counting per-company success/failure. The spec's `companies_queried` / `companies_with_jobs` stats require summing across the loop. The current code tracks `sources_succeeded` and `sources_failed` at the per-company level (not per-source), which conflates all companies across all ATS providers into one counter.

---

### Section 4.2: Deduplication Stats

**Current state:** `deduplicate_jobs()` in `src/processing/deduplication.py:29-68`:
```python
def deduplicate_jobs(jobs: List[Dict]) -> List[Dict]:
```
Accepts a flat `List[Dict]`, returns a flat `List[Dict]`. No per-source stats. No "count" return as the spec claims - the spec says "currently returns a count" which is wrong; it returns a list.

Called in `main.py:250`:
```python
deduped_jobs = deduplicate_jobs(all_jobs)
```

**Gap:** The function needs modification to accept a dict-of-lists and return per-source stats. However, the current design merges duplicates across sources using URL normalization and source authority (`merge_job_records()`, line 110). This cross-source merging means a job found in both Greenhouse and PSE will keep the Greenhouse version. The "after_dedup" count per source is ambiguous when a job spans sources.

**Gotchas:** The spec says `deduplicate_jobs()` "currently returns a count" - it does NOT. It returns `List[Dict]`. The proposed new signature `deduplicate_jobs(raw_jobs_by_source: dict) -> dict` would break the existing call at `main.py:250`.

**Suggestion:** Keep the existing function signature and add a wrapper or separate stats-collection function. Counting per-source dedup is tricky because dedup operates across sources. A simpler approach: count jobs per source before dedup, count the deduplicated total, and for `new_to_db` count during the upsert phase (Phase 5) by checking which upserts were inserts vs updates.

---

### Section 4.3: Filter Stats

**Current state:** `apply_hard_filters()` in `src/processing/filters.py:220-244`:
```python
def apply_hard_filters(jobs: List[Dict]) -> List[Dict]:
```
Returns a flat `List[Dict]`. Internally calls three filter functions in sequence:
1. `filter_by_location(jobs)` - line 236
2. `filter_by_title_exclusion(result)` - line 237
3. `filter_by_title_inclusion(result)` - line 238

Each sub-filter logs its own before/after counts but doesn't return them.

**Gap:** The spec proposes filter stages `passed_location`, `passed_seniority`, `passed_all`. The actual filters are:
- `filter_by_location` (location filter)
- `filter_by_title_exclusion` (bad-title removal)
- `filter_by_title_inclusion` (good-title requirement, with primary/desperate tiers)

There is **NO seniority filter**. The spec's `passed_seniority` stage doesn't correspond to anything in the code.

Note: The spec references `apply_filters()` - there IS a legacy alias at `filters.py:384`:
```python
def apply_filters(jobs: List[Dict]) -> List[Dict]:
    """Legacy alias for apply_hard_filters."""
    return apply_hard_filters(jobs)
```
But `main.py` calls `apply_hard_filters()` directly (line 256).

**Gotchas:** The filter funnel should be:
```
total_before_filters → passed_location → passed_title_exclusion → passed_title_inclusion (= passed_all)
```
Not: `total_before_filters → passed_location → passed_seniority → passed_all`

**Suggestion:** Update the spec's filter funnel to match actual filter stages:
```json
{
  "total_before_filters": 397,
  "passed_location": 220,
  "passed_title_exclusion": 156,
  "passed_title_inclusion": 43,
  "primary_roles": 28,
  "desperate_roles": 15
}
```
The primary/desperate breakdown is available because `filter_by_title_inclusion` already logs it (`filters.py:214-215`).

---

### Section 4.4: Scoring Stats

**Current state:** The pipeline calls `score_unscored_jobs_in_db(run_id)` (`src/main.py:297`), which:
```python
def score_unscored_jobs_in_db(run_id: str) -> int:
```
Returns just an `int` count of scored jobs. Defined in `src/processing/scoring.py:19-97`.

There is a separate `score_jobs(jobs, run_id) -> List[Dict]` function (`scoring.py:100-150`) that operates on in-memory jobs, but it's NOT used in the main pipeline.

**Gap:** `score_unscored_jobs_in_db()` would need to be modified to return a stats dict instead of just `int`. It already has access to per-category results internally (line 61: `category = normalize_category(result.get('category', 'LOW_FIT'))`) but doesn't aggregate them.

**Gotchas:** The spec proposes `score_jobs(jobs: list) -> dict` which would match the existing `score_jobs()` function signature - but that's the WRONG function. The pipeline uses `score_unscored_jobs_in_db()` which fetches from DB, not from the in-memory list. The scored jobs are pulled from the DB (those without `fit_category`), not from the `filtered_jobs` list that was just upserted.

**Suggestion:** Modify `score_unscored_jobs_in_db()` to return a dict:
```python
def score_unscored_jobs_in_db(run_id: str) -> dict:
    return {
        'total_scored': total_scored,
        'high': high_count,
        'medium': medium_count,
        'low': low_count,
        'exclude': exclude_count,
        'errors': error_count
    }
```
Note: use lowercase category names (`high`, `medium`, `low`, `exclude`) to match the actual DB values, not `HIGH_FIT`/`NOT_FIT` as in the spec.

---

### Section 4.5: Write `source_stats` at Run Completion

**Current state:** `complete_pipeline_run()` (`supabase_client.py:64-78`) updates `pipeline_runs` with `status`, `completed_at`, `jobs_discovered`, `jobs_new`, `jobs_scored`. It accepts a flat `stats: Dict[str, int]`.

**Gap:** Need to add `source_stats` JSONB to the update. The spec shows using `json.dumps()` but Supabase Python client handles dict→JSONB automatically, so `json.dumps()` is unnecessary and would double-encode.

**Gotchas:**
1. The spec shows `supabase.table('pipeline_runs').update(...)` but the actual pattern is `self.client.table('pipeline_runs').update(...)` - minor but important for copy-paste.
2. Don't use `json.dumps()` - pass the dict directly:
```python
self.client.table('pipeline_runs').update({
    ...existing fields...,
    'source_stats': source_stats_dict  # NOT json.dumps(source_stats_dict)
}).eq('id', run_id).execute()
```

---

### Section 4.6: Populate `job_sources` During Dedup

**Current state:** Deduplication (`src/processing/deduplication.py`) is a pure in-memory operation. It does NOT interact with the database. The DB write happens in Phase 5 of `main.py:266-284`, where `db.upsert_job(job)` is called per filtered job.

The existing `link_raw_to_canonical()` method (`supabase_client.py:314-325`) expects `raw_job_id` and `job_id` (both UUIDs), not `source` and `source_url` strings.

**Gap:** The spec proposes:
```python
supabase.table('job_sources').upsert({
    'job_id': promoted_job_id,
    'source': raw_job['source'],
    'source_url': raw_job['apply_url'],
    'discovered_at': raw_job['discovered_at']
}, on_conflict='job_id,source').execute()
```
This won't work because:
1. The columns `source`, `source_url`, `discovered_at` don't exist on `job_sources`
2. The unique constraint is `(raw_job_id, job_id)`, not `(job_id, source)`
3. Dedup doesn't have access to the database or `raw_job_id` values

**Suggestion:** Populate `job_sources` in Phase 5 (storage), not during dedup. After `save_raw_jobs()` and `upsert_job()`, query the raw_job IDs back and link them:

Alternatively, since `save_raw_jobs()` saves ALL `all_jobs` and `upsert_job()` uses `canonical_url` as the conflict key, you could do a batch SQL join after both operations to link raw_jobs to canonical jobs by URL matching. This avoids per-job round trips.

---

### Section 5.1: Summary Bar

**Current state:** The jobs page (`dashboard/src/app/page.tsx`) is a `'use client'` component. It fetches all jobs with:
```typescript
supabase.from('jobs').select('*, companies (name)')
```
Client-side filtering is done in `useMemo` (lines 113-196). There is no summary bar.

**Gap:** The proposed SQL:
```sql
SELECT
    count(*) FILTER (WHERE is_active) as active_jobs,
    count(*) FILTER (WHERE fit_category = 'HIGH_FIT' AND is_active) as high_fit,
    count(*) FILTER (WHERE NOT is_seen AND is_active) as unseen
FROM jobs;
```
Has THREE problems:
1. **`is_active` does not exist on `jobs`** - only on `companies`. The equivalent is `NOT is_hidden` (see `schema.sql:110`).
2. **`is_seen` does not exist on `jobs`** at all. There's no concept of "seen" in the schema.
3. **`fit_category = 'HIGH_FIT'`** should be `fit_category = 'high'` - the DB stores lowercase normalized values (`schema.sql:105`: `CHECK (fit_category IN ('high', 'medium', 'low', 'exclude'))`).

**Gotchas:** The dashboard already fetches ALL jobs client-side and counts `filteredJobs.length` inline (`page.tsx:452`). A summary bar could be computed from the already-loaded data without any new API call.

**Suggestion:** Compute summary stats client-side from the existing `jobs` state array in `page.tsx` instead of a new API route. This avoids an extra round-trip and stays consistent with the existing pattern. Corrected logic:
```typescript
const activeJobs = jobs.filter(j => !j.is_hidden).length
const highFit = jobs.filter(j => !j.is_hidden && j.fit_category === 'high').length
```
For "unseen" you'd need to add an `is_seen`/`last_viewed_at` column first, or drop this metric.

---

### Section 5.2: Source Breakdown Chips

**Current state:** No source breakdown exists in the UI. The `job.source` field is available on every job in the client-side `jobs` array.

**Gap:** The proposed SQL joins `job_sources` with `jobs`:
```sql
SELECT source, count(DISTINCT job_id) as job_count
FROM job_sources
JOIN jobs ON jobs.id = job_sources.job_id
WHERE jobs.is_active = true
GROUP BY source
```
Problems:
1. `jobs.is_active` doesn't exist (use `NOT jobs.is_hidden`)
2. `job_sources` has no `source` column (see Section 3.2)
3. `job_sources` is currently unpopulated

**Suggestion:** Since every `jobs` row already has a `source` column (`schema.sql:88`), you can compute this entirely from the already-loaded client-side data:
```typescript
const sourceCounts = jobs.reduce((acc, job) => {
  if (!job.is_hidden) {
    acc[job.source] = (acc[job.source] || 0) + 1
  }
  return acc
}, {} as Record<string, number>)
```
This is simpler, requires no new table writes or API routes, and gives the same result for single-source jobs (which is ~99% of jobs since dedup keeps the highest-authority source). Cross-source coverage tracking via `job_sources` is a separate concern that doesn't need to block source chips.

---

### Section 6.1: Analytics Page Layout

**Current state:** No `/analytics` page exists. The nav bar (`dashboard/src/components/nav.tsx:7-13`) has routes: `/`, `/pipeline`, `/runs`, `/companies`, `/errors`.

**Gap:** Need to add `/analytics` route to nav and create the page.

**Gotchas:** None. Adding a new page follows the existing pattern.

---

### Section 6.2: Source Performance Table

**Current state:** The `pipeline_runs` table doesn't have `source_stats` yet. The runs page (`dashboard/src/app/runs/page.tsx`) shows `jobs_discovered`, `jobs_new`, `jobs_scored` per run.

**Gap:** Depends on Step 1 (adding `source_stats` column and populating it). The proposed SQL is correct for querying JSONB.

**Gotchas:**
1. The HIGH_FIT query references `j.detected_at` which doesn't exist - the correct column is `j.first_seen_at`.
2. `fit_category = 'HIGH_FIT'` should be `fit_category = 'high'` (same for MEDIUM_FIT → medium, etc.).
3. The query joins `job_sources` which has wrong schema assumptions (see Section 3.2).

**Suggestion:** For fit distribution by source, since `jobs.source` already exists, skip `job_sources` entirely:
```sql
SELECT
    source,
    count(*) FILTER (WHERE fit_category = 'high') as high,
    count(*) FILTER (WHERE fit_category = 'medium') as medium,
    count(*) FILTER (WHERE fit_category = 'low') as low,
    count(*) FILTER (WHERE fit_category = 'exclude') as not_fit
FROM jobs
WHERE first_seen_at > now() - interval '7 days'
GROUP BY source;
```

---

### Section 6.3: Jobs Over Time

**Current state:** No time series data exists. Would depend on `source_stats` JSONB.

**Gap:** Depends on Section 3.1.

**Gotchas:** The spec says "Use Recharts `<LineChart>`" but Recharts is NOT installed in the dashboard. See Section 9 for details.

---

### Section 6.4: Fit Distribution by Source

**Current state:** Can be computed from the existing `jobs` table using `source` and `fit_category` columns, no `job_sources` join needed.

**Gap:** Minimal - just a new query and UI component.

**Gotchas:** Use lowercase fit categories in queries.

---

### Section 6.5: Filter Funnel

**Current state:** No filter stats are persisted. The individual filter functions log to stdout but don't return counts.

**Gap:** Need to capture intermediate counts in `apply_hard_filters()`.

**Gotchas:** The funnel stages in the spec don't match reality:
- Spec: `total_raw → after_dedup → passed_location → passed_seniority → passed_all → scored HIGH/MED`
- Actual: `total_raw → after_dedup → passed_location → passed_title_exclusion → passed_title_inclusion → scored high/medium`

---

### Section 7: API Endpoints

**Current state:** The dashboard has existing API routes at:
- `dashboard/src/app/api/applications/route.ts`
- `dashboard/src/app/api/applications/[id]/route.ts`
- `dashboard/src/app/api/applications/[id]/notes/route.ts`
- `dashboard/src/app/api/gmail/sync/route.ts`
- `dashboard/src/app/api/profile/route.ts`
- `dashboard/src/app/api/scan/route.ts`
- `dashboard/src/app/api/enrich/route.ts`

All use the Next.js App Router pattern with `export async function GET(request)` / `POST(request)`.

The existing Supabase client for API routes uses the **anon key** (`dashboard/src/lib/supabase.ts:1-6`):
```typescript
const supabaseAnonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!
export const supabase = createClient(supabaseUrl, supabaseAnonKey)
```

**Gap:** The 4 proposed analytics API routes (`/api/analytics/summary`, `/api/analytics/sources`, `/api/analytics/timeseries`, `/api/analytics/funnel`) follow the established pattern and are straightforward to add.

**Gotchas:**
1. The summary endpoint's `is_active` and `is_seen` fields don't exist (see Section 5.1).
2. All fit category references need to be lowercase.
3. The `source_breakdown` in the summary endpoint can use `jobs.source` directly.

**Suggestion:** For the summary endpoint, consider computing everything client-side instead of a server API route, since the jobs page already loads all jobs. Only the analytics page (which has different data needs) warrants dedicated API routes.

---

### Section 8: Implementation Order

**Current state:** The proposed order is:
1. Add `source_stats` column + per-source counters in `main.py`
2. Populate `job_sources` during dedup
3. Jobs page summary bar
4. Jobs page source chips
5. Analytics page: Source Performance Table
6. Analytics page: Jobs Over Time chart
7. Analytics page: Fit Distribution
8. Analytics page: Filter Funnel

**Gotchas:**
- Step 2 should be moved to AFTER Step 1. But more importantly, it should be "Populate `job_sources` during Phase 5 (storage)" not "during dedup" since dedup is a pure in-memory operation.
- Steps 3-4 (summary bar and source chips) do NOT need Steps 1-2 as prerequisites. They can use the existing `jobs.source` column and client-side computation. The spec treats them as sequential but they're independent.

**Suggestion:** Revised order:
1. Add `source_stats` column + per-source counters in `main.py` (Python)
2. Fix filter stats to match actual filter stages (Python)
3. Populate `job_sources` during Phase 5 storage (Python)
4. Install Recharts in dashboard (npm)
5. Jobs page summary bar + source chips (client-side, no API needed)
6. Analytics page: Source Performance Table (needs API + `source_stats`)
7. Analytics page: Filter Funnel (needs API + `source_stats`)
8. Analytics page: Jobs Over Time chart (needs API + `source_stats`)
9. Analytics page: Fit Distribution (can use `jobs.source` directly)

Steps 1-3 are pipeline (Python). Steps 4-9 are dashboard (Next.js). Steps 5 and 9 are independent of 1-3.

---

### Section 9: Tech Stack for Dashboard Components

**Current state:** Dashboard `package.json` dependencies:
```json
{
  "@supabase/supabase-js": "^2.94.1",
  "@tanstack/react-table": "^8.21.3",
  "date-fns": "^4.1.0",
  "lucide-react": "^0.563.0",
  "next": "16.1.6",
  "react": "19.2.3",
  "react-dom": "19.2.3"
}
```

**Gap:** **Recharts is NOT installed.** The spec says "Already available in the artifact environment" which is incorrect - this is a real Next.js project, not an artifact. Recharts needs to be installed:
```
npm install recharts
```

**Gotchas:** The dashboard uses React 19 and Next.js 16. Verify Recharts compatibility with React 19 before installing. An alternative is to use a lighter-weight library or even native SVG/CSS bar charts for the simple visualizations needed (the funnel is just horizontal bars, the source table is just a table).

**Suggestion:** Install Recharts if charts are desired. But for the filter funnel (Section 6.5), a pure Tailwind CSS horizontal bar chart is simpler and avoids a new dependency. Only the time series line chart (Section 6.3) truly benefits from a charting library.

---

### Section 10: Source Color Map

**Current state:** N/A (new feature).

**Gap:** Missing sources that exist in the codebase:
- `indeed` - needs a color
- `workday_api` - needs a color
- `yc_discovered` - only discovers companies, not jobs directly, so might not need a color

**Suggestion:** Extended color map:
| Source | Color | Tailwind |
|---|---|---|
| `greenhouse_api` | Green | `bg-green-500` |
| `google_pse` | Blue | `bg-blue-500` |
| `lever_api` | Purple | `bg-purple-500` |
| `ashby_api` | Orange | `bg-orange-500` |
| `builtin` | Teal | `bg-teal-500` |
| `wellfound` | Pink | `bg-pink-500` |
| `indeed` | Indigo | `bg-indigo-500` |
| `workday_api` | Amber | `bg-amber-500` |

---

## Specific Answers to Checklist Questions

### Q: Does `main.py` use a flat `all_jobs` list or something else?
**A:** Flat list. Variable name: `all_jobs` (`main.py:106`). Extended with `.extend()` per source. No per-source attribution.

### Q: What does `deduplicate_jobs()` actually accept and return today?
**A:** `deduplicate_jobs(jobs: List[Dict]) -> List[Dict]` (`deduplication.py:29`). Accepts flat list, returns flat deduped list. Does NOT return a count as the spec claims.

### Q: What does `apply_filters()` (or equivalent) accept and return today?
**A:** `apply_hard_filters(jobs: List[Dict]) -> List[Dict]` (`filters.py:220`). There's a legacy alias `apply_filters()` at `filters.py:384` that delegates to `apply_hard_filters()`. Pipeline calls `apply_hard_filters()` directly (`main.py:256`). Returns flat list.

### Q: What does `score_jobs()` (or equivalent) accept and return today?
**A:** Pipeline uses `score_unscored_jobs_in_db(run_id: str) -> int` (`scoring.py:19`). Fetches unscored from DB, scores in batches, returns count. There's a separate `score_jobs(jobs: List[Dict], run_id: str) -> List[Dict]` (`scoring.py:100`) for in-memory scoring but it's NOT used in the pipeline.

### Q: Does the `job_sources` table exist? Is there a unique constraint?
**A:** Yes, it exists (`schema.sql:135-143`). Columns: `id, raw_job_id (UUID FK), job_id (UUID FK), created_at`. Unique constraint: `(raw_job_id, job_id)`. This is DIFFERENT from what the spec assumes (`job_id, source`). The table has no `source` or `source_url` columns.

### Q: What's the actual dashboard data fetching pattern?
**A:** All pages are `'use client'` components. Data is fetched in `useEffect` hooks using the Supabase JS client directly (`supabase.from('table').select(...)`) on the client side. No server components, no SWR, no React Query. API routes exist for mutation operations (`/api/scan`, `/api/enrich`, `/api/applications`) but reads are all direct Supabase client calls.

### Q: Does the dashboard already have API routes, or does it query Supabase directly?
**A:** Both. Reads use direct Supabase client queries. Writes/actions use API routes. There are 7 existing API route files. For analytics, the reads-only endpoints (`/api/analytics/*`) are somewhat inconsistent with the existing pattern of direct client reads. Consider making the analytics page also read directly from Supabase client-side, unless the queries are too complex for the Supabase JS SDK (e.g., JSONB extraction).

### Q: What charting libraries are available in the dashboard's `package.json`?
**A:** **None.** No charting library is installed. The spec incorrectly states Recharts is "Already available." It would need to be installed via `npm install recharts`.

---

## Major Suggestions Summary

1. **Fix `job_sources` schema assumptions throughout the spec.** Either use the existing table structure (Option A: join through `raw_jobs` for source info) or redesign with a migration. The spec as written will fail on every `job_sources` query.

2. **Fix all SQL queries that reference non-existent columns:** `jobs.is_active` → `NOT jobs.is_hidden`, `jobs.is_seen` → drop or add column, `jobs.detected_at` → `jobs.first_seen_at`, `fit_category = 'HIGH_FIT'` → `fit_category = 'high'`.

3. **Install Recharts** before starting dashboard work, or choose a lighter alternative.

4. **Fix filter funnel stages** to match actual code: location → title_exclusion → title_inclusion (not location → seniority → all).

5. **Add missing sources** (indeed, builtin, wellfound, workday_api) to the source_results dict and color map.

6. **For summary bar and source chips (Steps 3-4), skip API routes** - compute client-side from existing loaded data. This matches the dashboard's existing pattern and avoids unnecessary complexity.

7. **Fix `jobs_new` bug** in the existing pipeline while touching `complete_pipeline_run()` - the stats dict populates `jobs_ingested` but `complete_pipeline_run()` reads `jobs_new` which is never set.

8. **Populate `job_sources` in Phase 5 (storage), not during dedup.** Dedup is pure in-memory; the DB writes happen in Phase 5.

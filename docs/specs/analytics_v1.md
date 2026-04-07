# Tech Spec: Pipeline Analytics v1.0

**Status:** Ready for Implementation
**Parent Documents:** Tech Spec Job Search Agent v1.0, PRD v3
**Scope:** Pipeline health, source tuning, market intelligence foundations

---

## 1. Problem Statement

The pipeline runs daily but operates as a black box. You can see that jobs appear (or don't), but you can't answer:

- "Is Greenhouse actually finding me anything, or is it all coming from PSE?"
- "Lever API has been returning zero jobs for a week. Is it broken or are there genuinely no Lever listings?"
- "Am I filtering out too many jobs at the location step? What's the funnel look like?"
- "Which sources produce the highest ratio of HIGH_FIT jobs?"

The data to answer these questions is latent in `raw_jobs` and `jobs`, but nothing queries, aggregates, or surfaces it.

---

## 2. Design Decisions

**Key principle:** No new tables. The data already exists in `raw_jobs`, `jobs`, `pipeline_runs`, and `pipeline_errors`. We need:

1. A new JSONB column on `pipeline_runs` to store per-source stats at write time (cheap, avoids re-querying raw_jobs on every dashboard load)
2. Dashboard queries that aggregate across runs for time series
3. Populate `job_sources` (the table that exists but is never written to)

**What we are NOT building:**
- Real-time streaming analytics
- Exportable CSV reports
- Predictive models ("you'll run out of Greenhouse jobs in 3 weeks")
- Separate analytics database

---

## 3. Data Layer Changes

### 3.1 New Column: `pipeline_runs.source_stats`

```sql
ALTER TABLE pipeline_runs ADD COLUMN source_stats jsonb;
```

Written at the end of each pipeline run. Shape:

```json
{
  "google_pse": {
    "raw_found": 24,
    "after_dedup": 18,
    "new_to_db": 6,
    "errors": 1,
    "tokens_discovered": 2
  },
  "greenhouse_api": {
    "raw_found": 312,
    "companies_queried": 27,
    "companies_with_jobs": 19,
    "companies_errored": 1,
    "after_dedup": 280,
    "new_to_db": 12
  },
  "lever_api": {
    "raw_found": 89,
    "companies_queried": 10,
    "companies_with_jobs": 7,
    "companies_errored": 0,
    "after_dedup": 85,
    "new_to_db": 4
  },
  "ashby_api": {
    "raw_found": 15,
    "companies_queried": 5,
    "companies_with_jobs": 3,
    "companies_errored": 0,
    "after_dedup": 14,
    "new_to_db": 2
  },
  "scoring": {
    "scored": 24,
    "high_fit": 3,
    "medium_fit": 7,
    "low_fit": 8,
    "not_fit": 6,
    "errors": 0
  },
  "filters": {
    "total_before_filters": 397,
    "passed_location": 156,
    "passed_seniority": 134,
    "passed_all": 120,
    "filtered_out": 277
  }
}
```

**Why JSONB instead of a normalized table:** This is append-only, read-rarely data. The shape may evolve as sources are added (BuiltIn, Wellfound). JSONB lets us add keys without migrations. Querying is slightly less convenient but Postgres JSONB operators handle it fine.

### 3.2 Populate `job_sources` Table

The `job_sources` table already exists but `main.py` never writes to it. Fix this during the deduplication/promotion step:

When a raw job is promoted to `jobs`, insert a row into `job_sources`:

```sql
INSERT INTO job_sources (job_id, source, source_url, discovered_at)
VALUES ($1, $2, $3, now())
ON CONFLICT DO NOTHING;
```

When a raw job matches an existing canonical job (dedup hit), still insert a `job_sources` row if that source hasn't been recorded for that job yet. This tracks cross-source coverage.

### 3.3 New Index

```sql
CREATE INDEX idx_job_sources_job_id ON job_sources(job_id);
CREATE INDEX idx_job_sources_source ON job_sources(source);
CREATE INDEX idx_raw_jobs_source ON raw_jobs(source);
```

---

## 4. Pipeline Code Changes

### 4.1 Per-Source Counters in `main.py`

Replace the flat `all_jobs` list with a dict-of-lists keyed by source. Track per-source stats as each phase completes.

```python
# Before (current)
all_jobs = []
all_jobs.extend(pse_jobs)
all_jobs.extend(greenhouse_jobs)
# ... flat list, no attribution

# After
source_results = {
    'google_pse': {'jobs': [], 'companies_queried': 0, 'companies_with_jobs': 0, 'errors': 0},
    'greenhouse_api': {'jobs': [], 'companies_queried': 0, 'companies_with_jobs': 0, 'errors': 0},
    'lever_api': {'jobs': [], 'companies_queried': 0, 'companies_with_jobs': 0, 'errors': 0},
    'ashby_api': {'jobs': [], 'companies_queried': 0, 'companies_with_jobs': 0, 'errors': 0},
}

# Each source populates its own bucket
source_results['greenhouse_api']['jobs'].extend(greenhouse_jobs)
source_results['greenhouse_api']['companies_queried'] = len(greenhouse_companies)
# etc.
```

### 4.2 Deduplication Stats

`deduplicate_jobs()` currently returns a count. Enhance it to return per-source dedup stats:

```python
def deduplicate_jobs(raw_jobs_by_source: dict) -> dict:
    """
    Returns:
    {
        'source_stats': {
            'greenhouse_api': {'before': 312, 'after': 280, 'new': 12},
            'lever_api': {'before': 89, 'after': 85, 'new': 4},
            ...
        },
        'promoted_jobs': [...]  # unique jobs to write
    }
    """
```

### 4.3 Filter Stats

`filters.py` currently returns a filtered list. Enhance to return a breakdown:

```python
def apply_filters(jobs: list) -> dict:
    """
    Returns:
    {
        'passed': [...],
        'stats': {
            'total_before': 397,
            'passed_location': 156,
            'passed_seniority': 134,
            'passed_all': 120,
            'filtered_out': 277
        }
    }
    """
```

### 4.4 Scoring Stats

`scoring.py` should return category counts alongside results:

```python
def score_jobs(jobs: list) -> dict:
    """
    Returns:
    {
        'scored_jobs': [...],
        'stats': {
            'total': 24,
            'high_fit': 3,
            'medium_fit': 7,
            'low_fit': 8,
            'not_fit': 6,
            'errors': 0
        }
    }
    """
```

### 4.5 Write `source_stats` at Run Completion

At the end of `main.py`, assemble the full stats dict and write to `pipeline_runs`:

```python
source_stats = {
    source: {
        'raw_found': len(results['jobs']),
        'companies_queried': results.get('companies_queried', 0),
        'companies_with_jobs': results.get('companies_with_jobs', 0),
        'errors': results.get('errors', 0),
        'after_dedup': dedup_stats['source_stats'].get(source, {}).get('after', 0),
        'new_to_db': dedup_stats['source_stats'].get(source, {}).get('new', 0),
    }
    for source, results in source_results.items()
}
source_stats['scoring'] = scoring_stats
source_stats['filters'] = filter_stats

supabase.table('pipeline_runs').update({
    'source_stats': json.dumps(source_stats)
}).eq('id', run_id).execute()
```

### 4.6 Populate `job_sources` During Dedup

In the promotion step of `deduplication.py`:

```python
# After upserting to jobs table
supabase.table('job_sources').upsert({
    'job_id': promoted_job_id,
    'source': raw_job['source'],
    'source_url': raw_job['apply_url'],
    'discovered_at': raw_job['discovered_at']
}, on_conflict='job_id,source').execute()  # needs unique constraint added
```

Requires adding a unique constraint:

```sql
ALTER TABLE job_sources ADD CONSTRAINT uq_job_source UNIQUE(job_id, source);
```

---

## 5. Dashboard: Jobs Page Stats

### 5.1 Summary Bar

Renders at the top of the existing jobs list page. Shows at-a-glance pipeline health.

```
| 47 active jobs | 12 HIGH_FIT | 8 unseen | Last run: 6 hrs ago (completed) |
```

**Data source:** Single query on page load:

```sql
SELECT
    count(*) FILTER (WHERE is_active) as active_jobs,
    count(*) FILTER (WHERE fit_category = 'HIGH_FIT' AND is_active) as high_fit,
    count(*) FILTER (WHERE NOT is_seen AND is_active) as unseen
FROM jobs;
```

Plus fetch latest `pipeline_runs` row for last run timestamp and status.

### 5.2 Source Breakdown Chips

Row of pills/chips below the summary bar:

```
[Greenhouse: 312] [PSE: 89] [Lever: 45] [Ashby: 14]
```

**Data source:** Aggregate from `job_sources`:

```sql
SELECT source, count(DISTINCT job_id) as job_count
FROM job_sources
JOIN jobs ON jobs.id = job_sources.job_id
WHERE jobs.is_active = true
GROUP BY source
ORDER BY job_count DESC;
```

These are filter-independent (always show totals). Could be made filter-aware in a future iteration.

---

## 6. Dashboard: Analytics Page (`/analytics`)

### 6.1 Layout

Four sections, top to bottom:

1. **Source Performance Table** (current state)
2. **Jobs Over Time** (line chart)
3. **Fit Distribution by Source** (stacked bar or table)
4. **Filter Funnel** (horizontal bar or table)

### 6.2 Source Performance Table

Aggregates the latest N runs (default: 7 days).

| Source | Jobs Found (raw) | After Dedup | New to DB | HIGH_FIT | Errors | Last Success |
|--------|-----------------|-------------|-----------|----------|--------|-------------|
| Greenhouse API | 2,184 | 1,960 | 84 | 18 | 3 | 6 hrs ago |
| Google PSE | 168 | 142 | 22 | 5 | 0 | 6 hrs ago |
| Lever API | 623 | 595 | 28 | 7 | 1 | 6 hrs ago |
| Ashby API | 105 | 98 | 14 | 4 | 0 | 6 hrs ago |

**Data source:** Query `pipeline_runs.source_stats` JSONB across recent runs:

```sql
SELECT
    started_at,
    source_stats->'greenhouse_api'->>'raw_found' as gh_raw,
    source_stats->'greenhouse_api'->>'new_to_db' as gh_new,
    source_stats->'greenhouse_api'->>'errors' as gh_errors
    -- etc for each source
FROM pipeline_runs
WHERE status = 'completed'
  AND started_at > now() - interval '7 days'
ORDER BY started_at DESC;
```

Then sum client-side (or use a Postgres aggregate). Client-side is fine for 7 rows.

HIGH_FIT counts come from joining `job_sources` with `jobs`:

```sql
SELECT
    js.source,
    count(*) FILTER (WHERE j.fit_category = 'HIGH_FIT') as high_fit,
    count(*) FILTER (WHERE j.fit_category = 'MEDIUM_FIT') as medium_fit,
    count(*) FILTER (WHERE j.fit_category = 'LOW_FIT') as low_fit,
    count(*) FILTER (WHERE j.fit_category = 'NOT_FIT') as not_fit
FROM job_sources js
JOIN jobs j ON j.id = js.job_id
WHERE j.detected_at > now() - interval '7 days'
GROUP BY js.source;
```

### 6.3 Jobs Over Time (Line Chart)

X-axis: Date (last 30 days)
Y-axis: Count
Lines: One per source + total

**Data source:** Extract from `pipeline_runs.source_stats` per day:

```sql
SELECT
    date_trunc('day', started_at) as run_date,
    source_stats
FROM pipeline_runs
WHERE status = 'completed'
  AND started_at > now() - interval '30 days'
ORDER BY started_at;
```

Parse JSONB client-side, extract `new_to_db` per source per day. Use Recharts `<LineChart>`.

### 6.4 Fit Distribution by Source

Stacked bar chart or simple table. Shows what percentage of each source's jobs are HIGH/MEDIUM/LOW/NOT_FIT.

Answers: "Is Greenhouse giving me mostly junk, or is it a goldmine?"

**Data source:** Same query as the fit counts in 6.2, rendered as percentages.

### 6.5 Filter Funnel

Shows where jobs get eliminated. Horizontal bar chart:

```
Total raw jobs:       ████████████████████████████████  397
After dedup:          ██████████████████████            280
Passed location:      ████████████████                  156
Passed seniority:     █████████████                     134
Passed all filters:   ████████████                      120
Scored HIGH/MED:      ████                               34
```

**Data source:** `source_stats.filters` from latest pipeline run. Or aggregated across recent runs.

---

## 7. API Endpoints (Vercel)

### 7.1 GET `/api/analytics/summary`

Returns jobs page summary bar data.

```json
{
  "active_jobs": 47,
  "high_fit": 12,
  "unseen": 8,
  "last_run": {
    "started_at": "2025-02-05T12:00:00Z",
    "status": "completed",
    "jobs_discovered": 397,
    "jobs_new": 24
  },
  "source_breakdown": [
    {"source": "greenhouse_api", "count": 312},
    {"source": "google_pse", "count": 89},
    {"source": "lever_api", "count": 45},
    {"source": "ashby_api", "count": 14}
  ]
}
```

### 7.2 GET `/api/analytics/sources?days=7`

Returns per-source performance data for the analytics page.

```json
{
  "period_days": 7,
  "sources": [
    {
      "name": "greenhouse_api",
      "total_raw": 2184,
      "total_deduped": 1960,
      "total_new": 84,
      "high_fit": 18,
      "medium_fit": 32,
      "low_fit": 22,
      "not_fit": 12,
      "total_errors": 3,
      "last_success": "2025-02-05T12:00:00Z"
    }
  ]
}
```

### 7.3 GET `/api/analytics/timeseries?days=30`

Returns daily job counts per source for charting.

```json
{
  "period_days": 30,
  "series": [
    {
      "date": "2025-02-05",
      "greenhouse_api": 12,
      "lever_api": 4,
      "ashby_api": 2,
      "google_pse": 6,
      "total": 24
    }
  ]
}
```

### 7.4 GET `/api/analytics/funnel?days=7`

Returns filter funnel data.

```json
{
  "period_days": 7,
  "funnel": {
    "total_raw": 2780,
    "after_dedup": 2400,
    "passed_location": 1092,
    "passed_seniority": 938,
    "passed_all_filters": 840,
    "scored_high": 52,
    "scored_medium": 148
  }
}
```

---

## 8. Implementation Order

This is designed to be built incrementally. Each step is independently valuable.

| Step | What | Changes | Value |
|------|------|---------|-------|
| 1 | Add `source_stats` column + per-source counters in `main.py` | Pipeline code + 1 SQL migration | Every future run captures per-source data. Visible in Railway logs immediately. |
| 2 | Populate `job_sources` during dedup | `deduplication.py` + 1 SQL migration | Cross-source coverage data starts accumulating. |
| 3 | Jobs page summary bar | 1 API route + UI component | Instant health check without opening Supabase. |
| 4 | Jobs page source chips | Extend summary API + UI component | Source awareness on main page. |
| 5 | Analytics page: Source Performance Table | 1 API route + new page | Source tuning decisions become data-driven. |
| 6 | Analytics page: Jobs Over Time chart | 1 API route + Recharts component | Trend visibility. |
| 7 | Analytics page: Fit Distribution | Extend sources API + chart component | Source quality comparison. |
| 8 | Analytics page: Filter Funnel | 1 API route + chart component | Filter tuning visibility. |

**Estimated effort:** Steps 1-2 are pipeline work (Python). Steps 3-8 are dashboard work (Next.js/React). They can be done in parallel by separate agents if desired.

---

## 9. Tech Stack for Dashboard Components

| Component | Library | Notes |
|-----------|---------|-------|
| Charts | Recharts | Already available in the artifact environment. Line, Bar, and Area charts. |
| Table | Native HTML + Tailwind | No need for a table library at this scale. |
| Chips/pills | Tailwind badges | Simple `<span>` with background colors per source. |
| Date range selector | Simple dropdown | "Last 7 days / 14 days / 30 days". No calendar picker needed. |

---

## 10. Source Color Map

Consistent colors across all charts and chips:

| Source | Color | Hex | Tailwind |
|--------|-------|-----|----------|
| Greenhouse API | Green | #22c55e | `bg-green-500` |
| Google PSE | Blue | #3b82f6 | `bg-blue-500` |
| Lever API | Purple | #a855f7 | `bg-purple-500` |
| Ashby API | Orange | #f97316 | `bg-orange-500` |
| BuiltIn (future) | Teal | #14b8a6 | `bg-teal-500` |
| Wellfound (future) | Pink | #ec4899 | `bg-pink-500` |

---

*End of Analytics Tech Spec*

# Smoothness Overhaul — Integration Plan

**Date:** 2026-03-25
**Prereq:** All infrastructure from the smoothness overhaul is shipped (commits `db3faed`, `9b19b4b`, `a1b6693`). This plan wires the new capabilities into the pages that consume them.

## What's Built But Not Yet Wired

| Infrastructure | Where | Status |
|---------------|-------|--------|
| Match-feed sidecar API (`?include=matches,judges,stages`) | `route.ts` + `match-feed.ts` types | Server ready, client still uses `fetchSupplementalData` |
| Page cache module (`getCached` / `setCache` / `invalidate`) | `dashboard/src/lib/page-cache.ts` | Created, not imported anywhere |
| SummaryBar `precomputed` prop | `summary-bar.tsx` | Prop accepted, no parent passes it |
| `fetchAllMatchFeed` sidecar support | `match-feed.ts` URL builder | `include` param wired, but paginator drops sidecar data across pages |

## Task 1: Wire JD Match Page to Sidecar Data

**Goal:** Eliminate `fetchSupplementalData()` (~70 LOC) and the chunked Supabase calls it makes. JD Match Phase 1 goes from 2 serial steps (fetch jobs → fetch supplemental) to 1 step (fetch jobs with sidecar).

**Files to modify:**
- `dashboard/src/app/jd-match/page.tsx`
- `dashboard/src/lib/match-feed.ts`

### Step 1: Fix `fetchAllMatchFeed` pagination to preserve sidecar data

Currently `fetchAllMatchFeed` aggregates `items` across pages but drops sidecar fields. Since each page of results has its own sidecar keyed by job_id, we need to merge them.

**In `match-feed.ts`, modify `fetchAllMatchFeed`:**

```typescript
export async function fetchAllMatchFeed(
  req: Omit<MatchFeedRequest, 'cursor' | 'includeTotal'> & {
    maxRows?: number; includeTotal?: boolean; startCursor?: string | null
  }
): Promise<MatchFeedResponse> {
  const maxRows = req.maxRows ?? 5000
  let cursor: string | null = req.startCursor ?? null
  let totalCount: number | undefined
  const items: Job[] = []

  // Merge sidecar data across pages
  const allMatches: Record<string, any> = {}
  const allJudges: Record<string, any> = {}
  const allStages: Record<string, string> = {}

  while (items.length < maxRows) {
    const page = await fetchMatchFeedPage({
      ...req,
      cursor,
      includeTotal: cursor === null ? req.includeTotal : false,
    })

    if (typeof page.total_count === 'number' && totalCount == null) {
      totalCount = page.total_count
    }

    items.push(...page.items)

    // Merge sidecar data from this page
    if (page.requirement_matches) Object.assign(allMatches, page.requirement_matches)
    if (page.judge_reviews) Object.assign(allJudges, page.judge_reviews)
    if (page.application_stages) Object.assign(allStages, page.application_stages)

    if (!page.has_more || !page.next_cursor) {
      return {
        items: items.slice(0, maxRows),
        next_cursor: page.next_cursor,
        has_more: page.has_more && items.length >= maxRows,
        total_count: totalCount,
        // Include merged sidecar if any data was collected
        ...(Object.keys(allMatches).length > 0 ? { requirement_matches: allMatches } : {}),
        ...(Object.keys(allJudges).length > 0 ? { judge_reviews: allJudges } : {}),
        ...(Object.keys(allStages).length > 0 ? { application_stages: allStages } : {}),
      }
    }

    cursor = page.next_cursor
  }

  return {
    items: items.slice(0, maxRows),
    next_cursor: cursor,
    has_more: true,
    total_count: totalCount,
    ...(Object.keys(allMatches).length > 0 ? { requirement_matches: allMatches } : {}),
    ...(Object.keys(allJudges).length > 0 ? { judge_reviews: allJudges } : {}),
    ...(Object.keys(allStages).length > 0 ? { application_stages: allStages } : {}),
  }
}
```

### Step 2: Update `fetchData()` in JD Match page

Replace the two-step pattern:
```typescript
// OLD (2 steps, ~1200ms waterfall):
const feed = await fetchAllMatchFeed({ triageFilter: 'pass', pageSize: 300, maxRows: 300, includeTotal: true })
const supplemental = await fetchSupplementalData(feed.items)
```

With single-step sidecar:
```typescript
// NEW (1 step, sidecar included):
const feed = await fetchAllMatchFeed({
  triageFilter: 'pass',
  pageSize: 300,
  maxRows: 300,
  includeTotal: true,
  include: ['matches', 'judges', 'stages'],
})

// Convert sidecar Records to Maps (existing state format)
const matchMap = new Map<string, RequirementMatch[]>()
if (feed.requirement_matches) {
  for (const [jobId, data] of Object.entries(feed.requirement_matches)) {
    // Sidecar returns summary; for the matchMap we need to query full matches
    // on selection (lazy load). Store coverage info in a separate lightweight map.
    // ... OR keep fetchSupplementalData for full RequirementMatch[] data
  }
}
```

**Important design decision:** The sidecar API returns *coverage summaries* (`{ coverage, industry_fit, model }`) per job, not full `RequirementMatch[]` arrays with all columns. The JD Match page needs:
- **For the queue list:** coverage number + judge verdict — sidecar provides this
- **For the detail panel:** full `RequirementMatch[]` with all count columns — still needs lazy-load on selection

**Recommended approach:**
1. Use sidecar `requirement_matches` for queue-level coverage display (replaces the chunked coverage fetch)
2. Use sidecar `judge_reviews` for queue-level verdict display (replaces the chunked judge fetch)
3. Use sidecar `application_stages` for stage badges (replaces the chunked stages fetch)
4. Keep the existing lazy-load of full `RequirementMatch[]` data when a job is *selected* (this already works — see `RequirementDetail` component)
5. `jdReqMap` comes from the jobs response itself (`jd_requirements` column) — no change needed

This means `fetchSupplementalData` can be replaced with a simple conversion function that reads the sidecar data, NOT with new Supabase queries.

### Step 3: Update `loadRemaining()` for Phase 2

Same pattern — pass `include` to the Phase 2 `fetchAllMatchFeed` call and merge the sidecar maps.

### Step 4: Delete `fetchSupplementalData()`

Once both phases use sidecar data, the ~70 LOC function and its chunked Supabase queries can be removed entirely.

**Estimated impact:** ~1200ms waterfall eliminated. Network calls for JD Match Phase 1: 4-6 → 2 (one per 300-job page).

---

## Task 2: Integrate Page Cache Into Primary Pages

**Goal:** Return visits to any primary page show cached data immediately (0ms), with silent background revalidation.

**Files to modify:**
- `dashboard/src/app/page.tsx` (Jobs)
- `dashboard/src/app/jd-match/page.tsx` (JD Match)
- `dashboard/src/app/pipeline/page.tsx` (Pipeline)
- `dashboard/src/app/analytics/page.tsx` (Analytics)

### Pattern (same for all 4 pages):

```typescript
import { getCached, setCache, invalidate } from '@/lib/page-cache'

// In the fetch function:
async function fetchData(opts?: { silent?: boolean }) {
  const cacheKey = `jobs:${timeFilter}:${locationBucket}:${searchTrack}`  // parameterized
  const STALE_MS = 30_000  // 30s for Jobs, 60s for JD Match, 15s for Pipeline, 300s for Analytics

  // 1. Check cache — render immediately if hit
  if (!opts?.silent) {
    const cached = getCached<CachedData>(cacheKey, STALE_MS)
    if (cached) {
      applyData(cached)  // set state from cached data
      setLoading(false)
      // Fall through to revalidate silently
    }
  }

  // 2. Fetch fresh data (silently if cache was hit)
  try {
    const freshData = await actualFetch()
    applyData(freshData)
    setCache(cacheKey, freshData)
    if (!opts?.silent) setLoading(false)
  } catch (err) {
    console.error(err)
    if (!opts?.silent) setLoading(false)
  }
}
```

### Per-page cache keys and staleness:

| Page | Cache key | Staleness | What's cached |
|------|-----------|-----------|---------------|
| Jobs | `jobs:${timeFilter}:${locationBucket}:${searchTrack}:${showHidden}` | 30s | `{ jobs, coverageMap }` |
| JD Match | `jdMatch:${locationFilter}` | 60s | `{ jobs, matchMap, judgeMap, jdReqMap, stageMap }` |
| Pipeline | `pipeline:all` | 15s | `{ applications }` |
| Analytics | `analytics:${period}` | 300s | All analytics data objects |

### Cache invalidation on mutations:

| User action | Invalidation call |
|------------|-------------------|
| Hide/unhide job | `invalidate('jobs')` |
| Track/apply to job | `invalidate('jobs'); invalidate('jdMatch'); invalidate('pipeline')` |
| Score/rescore job | `invalidate('jobs'); invalidate('jdMatch')` |
| Change pipeline stage | `invalidate('pipeline')` |

Add these calls to the existing mutation handlers (`handleJobHidden`, `handleJobTracked`, etc.).

**Estimated impact:** Back-navigation is instant (0ms) for any page visited within its staleness window.

---

## Task 3: Pass Precomputed Stats to SummaryBar

**Goal:** Eliminate 4 redundant Supabase count queries that SummaryBar makes on every Jobs page load.

**File to modify:** `dashboard/src/app/page.tsx`

### Implementation:

After `fetchJobs()` completes and sets `jobs` state, compute stats and pass to SummaryBar:

```typescript
// In page.tsx, compute stats from loaded data
const summaryStats = useMemo(() => {
  if (loading || jobs.length === 0) return undefined
  const todayStart = new Date()
  todayStart.setHours(0, 0, 0, 0)
  return {
    activeJobs: jobs.filter(j => !j.is_hidden).length,
    triagePass: jobs.filter(j => !j.is_hidden && j.triage_verdict === 'PASS').length,
    newToday: jobs.filter(j => new Date(j.first_seen_at) >= todayStart).length,
    // lastRun still needs its own query — keep SummaryBar's pipeline_runs fetch
  }
}, [jobs, loading])

// In JSX:
<SummaryBar precomputed={summaryStats} />
```

**Note:** The Jobs page only loads jobs matching the current time/location/track filters. SummaryBar currently shows *global* counts (all active jobs, not just filtered). Two options:
- **Option A:** Keep SummaryBar's own queries for accurate global counts, just share `lastRun` query. Saves 1 query instead of 4.
- **Option B:** Accept that counts reflect the current filter and pass all stats. Saves all 4 queries but counts may be lower than expected.

**Recommended: Option A** — share only `lastRun` since the count semantics don't match. The 3 count queries are cheap (`HEAD` requests with `count: 'exact'`) and return accurate global numbers.

Actually, the simplest useful change: pass no precomputed stats but add the `lastRun` data from a shared pipeline_runs query. The counts are fine as-is — they're fast parallel HEAD queries. The real win here is small. **Defer this to lowest priority.**

---

## Execution Order

```
1. Task 1 (JD Match sidecar wiring)     — highest impact (~1200ms saved), ~1 hour
2. Task 2 (page cache integration)      — second highest (instant back-nav), ~1 hour
3. Task 3 (SummaryBar)                  — lowest impact, ~15 min (or defer)
```

## Verification

After each task:
1. `cd dashboard && npm run build` — must pass
2. Manual test: navigate between pages, verify data loads correctly
3. For Task 1: verify JD Match loads with coverage/verdict data visible in queue
4. For Task 2: navigate Jobs→Analytics→Jobs — second visit should show cached data instantly (no skeleton flash)

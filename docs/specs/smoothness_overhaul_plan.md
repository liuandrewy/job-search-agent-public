# Smoothness Overhaul — Implementation Plan (v2)

**Author:** Claude Code
**Date:** 2026-03-24
**Status:** Revised — incorporates Opus architect + Sonnet code reviewer + Codex CLI review feedback

## Changes from v1

| v1 Decision | Reviewer Feedback | v2 Decision |
|-------------|------------------|-------------|
| SWR library (4.5KB, 7 hooks, 18 files) | Opus: "Overkill — 40-line module cache gets 90%". Sonnet: "CacheProvider contradicts server component layout" | **Drop SWR. Use 40-line module-level Map cache** |
| Analytics 8→2 bundle endpoints | Opus: "Net negative — slowest sub-query blocks progressive rendering" | **Keep 8 parallel endpoints. No bundling.** |
| Realtime subscriptions (Tier 3) | Opus: "Premature — high complexity, low daily value for single user". Sonnet: "RLS migration needs verification" | **Cut from v1. Ship as separate future initiative.** |
| Pipeline orchestrator "zero modifications" | Sonnet: "`_process_job` needs 10 args, `judge_one_job` needs pre-built client, `triage_batch` needs `write_triage_results`". Codex: "signature mismatches confirmed" | **Add wrapper functions. Acknowledge refactoring needed.** |
| Coverage RPC formula | All 3 reviewers: "Misses multi-model dedup — returns duplicate rows" | **Fix with DISTINCT ON + model preference ordering** |
| Skeletons for 6+ pages | Opus: "Only worth it for 3 pages given cache layer" | **3 pages only: Jobs, JD Match, Pipeline** |
| SWR before API consolidation | Opus: "Backwards — hooks get rewritten when APIs change" | **API consolidation first, then cache layer** |
| Match-feed sidecar files | Codex: "Plan misses dashboard/src/lib/match-feed.ts" | **Add match-feed.ts to modification list** |

---

## Problem Statement

The dashboard and pipeline have friction points that make the system feel sluggish:

1. Every page shows a blank spinner (1-5s) — no structural preview
2. Every navigation re-fetches from scratch — no caching
3. Scoring pipeline runs sequentially — triage must finish before grade/judge start
4. Chatty query patterns — Jobs page makes 5 sequential coverage queries, JD Match has a supplemental data waterfall

## Goals

- Perceived instant page loads via skeleton screens + cached data
- Zero-wait back-navigation via simple route cache
- Fewer, smarter API calls eliminating waterfalls
- Parallel scoring pipeline with ~30s time-to-first-result

## Non-Goals (cut from v1)

- ~~SWR library~~ — replaced by simple module-level cache
- ~~Supabase Realtime subscriptions~~ — deferred to future initiative
- ~~Analytics endpoint bundling~~ — 8 parallel requests is the correct pattern
- SSR/RSC conversion
- Animation library (framer-motion etc.)

---

## Plan A: Dashboard Speed (3 days)

### A1. Navigation Progress Bar

Thin 2px animated bar at page top on every route change (GitHub/YouTube style).

**Files to create:**
- `dashboard/src/components/navigation-progress.tsx` (~60 LOC)

**Files to modify:**
- `dashboard/src/app/globals.css` — progress bar keyframe animation
- `dashboard/src/app/layout.tsx` — render `<NavigationProgress />` inside body

**Implementation:** Uses `usePathname()` to detect route changes. CSS keyframe: quick ramp to ~80%, hold, complete to 100% + fade. Fixed position at `top: 0`, `z-index: 9999`, `height: 2px`.

**Risk:** None.

### A2. Skeleton Screens (3 pages only)

Replace spinners with content-shaped pulsing placeholders on the 3 highest-traffic pages.

**Architecture:** Shared primitive library + per-page compositions. Inline conditional rendering (not `loading.tsx`). Also add `loading.tsx` for free route-transition coverage.

**Files to create:**
```
dashboard/src/components/skeleton.tsx                      — Skeleton, SkeletonText, SkeletonTable, SkeletonCard primitives
dashboard/src/components/skeletons/jobs-table-skeleton.tsx  — real headers + 10 pulsing rows
dashboard/src/components/skeletons/jd-match-skeleton.tsx    — header + filters + queue rows + detail panel
dashboard/src/components/skeletons/pipeline-skeleton.tsx    — stat cards + kanban card grid
dashboard/src/app/loading.tsx                               — route-level (reuses JobsTableSkeleton)
dashboard/src/app/jd-match/loading.tsx
dashboard/src/app/pipeline/loading.tsx
```

**Files to modify:**
```
dashboard/src/app/page.tsx:774           — <Loading /> → <JobsTableSkeleton />
dashboard/src/app/jd-match/page.tsx:462  — remove early return, move header+filters outside loading gate
dashboard/src/app/pipeline/page.tsx:185  — loading text → <PipelineCardsSkeleton />
```

**JD Match restructuring (most impactful change):**
The current `if (loading) return <Loading />` at line 462 hides the *entire page*. Fix:
1. Extract header JSX (lines 466-488) and filter bar (lines 491-525) to render unconditionally
2. Gate only `<JobQueue>` and detail panel behind loading check
3. Show `<JdMatchQueueSkeleton />` in the queue area during loading
4. Result: page title, subtitle ("0 jobs" initially), and filters visible immediately

**Layout shift prevention:** Skeleton elements use identical CSS classes as real content (same grid, same table columns, same padding). Content wrapped in `animate-in fade-in duration-300`.

### A3. Simple Route-Level Cache

**Problem:** Every navigation re-fetches from scratch. Returning to a page shows spinner for 1-5s.

**Solution:** A 40-line module-level `Map` cache using the existing `useSyncExternalStore` pattern (proven by `toast.tsx` and `enrich-progress-bar.tsx`). Shows cached data instantly on return visits, revalidates in background.

**Files to create:**
- `dashboard/src/lib/page-cache.ts` (~45 LOC)

```typescript
// Module-level cache — no context provider, no library
interface CacheEntry<T> { data: T; timestamp: number }
const cache = new Map<string, CacheEntry<unknown>>()

export function getCached<T>(key: string, maxAgeMs: number): T | null {
  const entry = cache.get(key) as CacheEntry<T> | undefined
  if (!entry) return null
  if (Date.now() - entry.timestamp > maxAgeMs) return null
  return entry.data
}

export function setCache<T>(key: string, data: T): void {
  cache.set(key, { data, timestamp: Date.now() })
}

export function invalidate(keyPrefix: string): void {
  for (const key of cache.keys()) {
    if (key.startsWith(keyPrefix)) cache.delete(key)
  }
}
```

**Files to modify (4 primary pages):**
```
dashboard/src/app/page.tsx               — check getCached('jobs:...') on mount, setCache on load
dashboard/src/app/jd-match/page.tsx      — check getCached('jdMatch') on mount
dashboard/src/app/pipeline/page.tsx      — check getCached('pipeline') on mount
dashboard/src/app/analytics/page.tsx     — check getCached('analytics:...') on mount
```

**Integration pattern per page:**
```typescript
// On mount, check cache first
const cached = getCached<JobsData>(cacheKey, 30_000) // 30s staleness
if (cached) {
  setJobs(cached.jobs)
  setCoverageMap(cached.coverageMap)
  setLoading(false)
}
// Always fetch fresh data (silently if cache was hit)
fetchJobs({ silent: !!cached })
// On fetch complete, update cache
setCache(cacheKey, { jobs, coverageMap })
```

**Staleness per page:** Jobs 30s, JD Match 60s, Pipeline 15s, Analytics 300s.

**Cache invalidation:** Call `invalidate('jobs')` after hide/track/score mutations. Call `invalidate('jdMatch')` after apply actions. Existing `scheduleSilentRefresh` pattern stays unchanged.

**Memory budget:** ~7MB worst case. Module-level Map is garbage-collected on page unload.

**Why not SWR:** The CacheProvider would require a `'use client'` wrapper component since `layout.tsx` is a server component. The module-level cache avoids this entirely — no provider, no library, no package.json change. SWR's deduplicated requests and optimistic mutation helpers are nice but not worth the complexity for a single-user dashboard that already has working optimistic patterns.

### A4. Coverage Map RPC

**Problem:** Jobs page makes 5 sequential chunked Supabase calls for coverage scores (lines 393-428 of page.tsx). ~1000ms waterfall.

**Solution:** Single Postgres function with multi-model dedup (all 3 reviewers caught the original formula bug).

**Migration:** `scripts/migrations/056_coverage_map_rpc.sql`
```sql
CREATE OR REPLACE FUNCTION get_coverage_map(p_job_ids uuid[])
RETURNS TABLE(job_id uuid, coverage int) AS $$
  WITH ranked AS (
    SELECT rm.job_id, rm.strong_match_count, rm.match_count,
           rm.partial_count, rm.gap_count, rm.industry_fit,
           ROW_NUMBER() OVER (
             PARTITION BY rm.job_id
             ORDER BY ARRAY_POSITION(
               ARRAY['opus','sonnet','kimi','sonnet-compact','haiku'],
               rm.model
             ) NULLS LAST
           ) AS rn
    FROM requirement_matches rm
    WHERE rm.job_id = ANY(p_job_ids)
  )
  SELECT r.job_id,
    GREATEST(0, LEAST(100, ROUND(
      (r.strong_match_count * 1.0 + r.match_count * 0.75 + r.partial_count * 0.4)
      / NULLIF(r.strong_match_count + r.match_count + r.partial_count + r.gap_count, 0) * 100
      + CASE r.industry_fit WHEN 'strong' THEN 5 WHEN 'weak' THEN -20 ELSE 0 END
    )))::int AS coverage
  FROM ranked r
  WHERE r.rn = 1
$$ LANGUAGE sql STABLE;
```

**Key fix from review:** `ROW_NUMBER() OVER (PARTITION BY job_id ORDER BY ARRAY_POSITION(...))` picks the best model per job using the same preference list as the client code (`opus > sonnet > kimi > sonnet-compact > haiku`). `WHERE rn = 1` ensures exactly one row per job_id.

**Page change:** Replace the 35-line chunk loop (lines 393-428) with:
```typescript
const { data: coverageRows } = await supabase.rpc('get_coverage_map', { p_job_ids: jobIds })
const newCoverageMap: Record<string, number> = {}
for (const row of coverageRows || []) {
  newCoverageMap[row.job_id] = row.coverage
}
```

Also parallelize stages + coverage (both only need jobIds from step 1):
```typescript
const [stagesResult, coverageResult] = await Promise.all([
  supabase.from('applications').select('id, stage').in('id', appIds),
  supabase.rpc('get_coverage_map', { p_job_ids: jobIds }),
])
```

**Prerequisite:** Verify index on `requirement_matches(job_id)`.

**Impact:** 5 sequential calls → 1 RPC. ~700ms saved.

### A5. Match-Feed Sidecar Data

**Problem:** JD Match fetches jobs from `/api/jobs/match-feed`, then makes 4+ chunked follow-up calls for supplemental data. ~1200ms waterfall.

**Solution:** Extend match-feed API with `?include=matches,judges,stages`. Server fetches sidecar data in parallel after getting jobs.

**Response shape extension:**
```typescript
interface MatchFeedResponse {
  items: Job[]
  next_cursor: string | null
  has_more: boolean
  total_count?: number
  // NEW sidecar data (only when include param present)
  requirement_matches?: Record<string, { coverage: number; industry_fit: string; model: string }>
  judge_reviews?: Record<string, { verdict: string; confidence: number; adjusted_coverage: number }>
  application_stages?: Record<string, string>
}
```

**Multi-model dedup (server-side):** Apply the same best-model-per-job logic from the coverage RPC. Each `requirement_matches` entry in the sidecar returns only the best model's data.

**Files to create:** None.

**Files to modify:**
```
dashboard/src/app/api/jobs/match-feed/route.ts  — add include param, parallel sidecar queries
dashboard/src/lib/match-feed.ts                 — add include to MatchFeedRequest type + URL builder
dashboard/src/app/jd-match/page.tsx             — consume sidecar data, remove fetchSupplementalData()
```

**What stays separate:** Lazy-load of full `grades` + `summary` text for the selected job (triggered on click). These heavy text fields should not be bulk-loaded.

**Impact:** ~1200ms waterfall eliminated. Phase 1 calls: 1 instead of 5+.

### A6. SummaryBar Deduplication

**Problem:** `SummaryBar` component fires 4 independent Supabase queries redundant with the main Jobs page query.

**Solution:** Pass pre-computed stats as props from the Jobs page.

**Files to modify:**
```
dashboard/src/components/analytics/summary-bar.tsx  — accept optional stats props, skip queries if provided
dashboard/src/app/page.tsx                          — compute stats from loaded jobs, pass as props
```

**Impact:** 4 fewer Supabase round-trips per Jobs page load.

---

## Plan B: Keyboard Shortcuts (1 day)

Independent of Plan A. Can ship before, after, or concurrently.

### B1. Global Navigation Shortcuts

| Key | Action |
|-----|--------|
| `g j` | Navigate to Jobs |
| `g m` | Navigate to JD Match |
| `g p` | Navigate to Pipeline |
| `g a` | Navigate to Analytics |
| `/` | Focus search input |
| `Esc` | Close modal/drawer, blur search |
| `?` | Show shortcuts cheat sheet |

**Files to create:**
```
dashboard/src/components/keyboard-shortcuts.tsx    — global keydown handler (~120 LOC)
dashboard/src/components/keyboard-cheat-sheet.tsx  — modal showing all shortcuts
```

**Files to modify:**
```
dashboard/src/app/layout.tsx  — add <KeyboardShortcuts />
```

**Deferred:** `j`/`k` list traversal. Per Opus review, this is interdependent with virtualization (Tier 5.1) and should ship together, not separately.

---

## Plan C: Pipeline Orchestrator (2 days)

Python-only. Zero dashboard changes. Ships independently.

### C1. Parallel Pipeline Orchestrator

**Problem:** Triage must finish entirely before grade/judge can start. Time-to-first-scored-job: ~5 minutes.

**Solution:** asyncio orchestrator running triage, grade, and judge as concurrent streams with DB polling.

**Data independence (confirmed by all reviewers — no race conditions):**
| Stage | Writes to | Safe to run concurrently |
|-------|-----------|------------------------|
| Triage | `jobs.resume_fit_score` (trigger sets `triage_verdict`) | Yes — different columns |
| Grader | `jobs.jd_requirements`, `requirement_matches` | Yes — different table |
| Judge | `judge_reviews` | Yes — different table |

### Wrapper Functions (fixes from review)

All 3 reviewers caught that the existing functions can't be directly imported as-is. The orchestrator needs thin wrapper functions that handle setup:

**Triage wrapper:**
```python
async def _run_triage_batch(db, jobs):
    """Wrap triage_batch + write_triage_results (review: plan v1 omitted write step)."""
    results = await asyncio.to_thread(triage_batch, jobs)
    pass_count, fail_count, pass_ids = write_triage_results(db, jobs, results)
    return pass_count, fail_count
```

**Grader wrapper:**
```python
def _init_grader_context():
    """Build the 10 args that _process_job needs (review: plan v1 ignored these)."""
    career_profile, candidate_preferences = _read_candidate_inputs()
    run_dir = Path(f"_grader_runs/{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    run_dir.mkdir(parents=True, exist_ok=True)
    return {
        'model': 'deepseek/deepseek-v3-0324',
        'temperature': 0.3,
        'extract_temperature': 0.2,
        'max_tokens': 16000,
        'max_retries': 2,
        'retry_delay': 5.0,
        'run_dir': run_dir,
        'career_profile': career_profile,
        'candidate_preferences': candidate_preferences,
    }

async def _run_grade_job(pool, job, ctx):
    """Bridge _process_job into asyncio (review: needs 10 positional args)."""
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(pool, _process_job, job,
        ctx['model'], ctx['temperature'], ctx['extract_temperature'],
        ctx['max_tokens'], ctx['max_retries'], ctx['retry_delay'],
        ctx['run_dir'], ctx['career_profile'], ctx['candidate_preferences'])
```

**Judge wrapper:**
```python
def _init_judge_context():
    """Build AsyncOpenAI client + shared state (review: plan v1 glossed over this)."""
    from openai import AsyncOpenAI
    client = AsyncOpenAI(
        api_key=os.environ.get('KIMI_JUDGE_API_KEY') or os.environ.get('KIMI_API_KEY'),
        base_url=os.environ.get('KIMI_BASE_URL', 'https://integrate.api.nvidia.com/v1'),
    )
    career_profile, candidate_preferences = _read_candidate_inputs()
    return client, career_profile, candidate_preferences

async def _run_judge_job(sem, client, db, job, career_profile, candidate_preferences, results):
    """Wrap judge_one_job with coverage lookup (review: needs sonnet_coverage arg)."""
    # Fetch sonnet_coverage for this job
    coverage_row = db.table('requirement_matches').select('strong_match_count, match_count, partial_count, gap_count') \
        .eq('job_id', job['id']).maybe_single().execute()
    sonnet_coverage = 0
    if coverage_row.data:
        r = coverage_row.data
        total = r['strong_match_count'] + r['match_count'] + r['partial_count'] + r['gap_count']
        if total > 0:
            sonnet_coverage = int((r['strong_match_count'] + r['match_count'] * 0.75 + r['partial_count'] * 0.4) / total * 100)
    await judge_one_job(sem, client, db, job, career_profile, candidate_preferences, sonnet_coverage, results)
```

### Stream Architecture

```
pipeline_orchestrator.py
  |
  +-- TriageStream
  |     poll: fetch_untriaged_jobs(db, limit=50)  # note: param is 'limit', not 'batch_size'
  |     work: _run_triage_batch(db, jobs)          # wrapper handles write_triage_results
  |     drain: 3 consecutive empty polls → exit
  |
  +-- GraderStream
  |     init: _init_grader_context() → ctx dict with all 10 args
  |     poll: _select_jobs(limit=10, exclude_ids=in_flight)
  |     work: _run_grade_job(pool, job, ctx) via ThreadPoolExecutor(5)
  |     drain: 5 consecutive empty polls → exit
  |     note: _select_jobs creates its own DB client (review finding #8 — accepted)
  |
  +-- JudgeStream
  |     init: _init_judge_context() → (client, career_profile, candidate_preferences)
  |     poll: _fetch_unscored_eligible_jobs(db, location_filter=None)
  |     work: _run_judge_job(sem, client, db, job, ...) via asyncio.Semaphore(5)
  |     note: _fetch_unscored_eligible_jobs returns tuples — need to hydrate via _fetch_jobs_for_ids
  |     drain: 5 consecutive empty polls → exit
  |
  +-- ProgressReporter (every 5s)
        \r[02:34] T:180/200 (170P 30F) | G:45/100 (avg 8.2s) | J:12/50 (6s/3g/2m/1p) | 4m12s
```

**Per Opus review:** Start grader and judge immediately (no artificial 5s/10s delays). If triage hasn't produced PASS jobs yet, the first poll returns empty and backoff kicks in naturally.

### CLI

```bash
py scripts/pipeline_orchestrator.py                                    # all 3 streams
py scripts/pipeline_orchestrator.py --stages triage,grade              # subset
py scripts/pipeline_orchestrator.py --triage-limit 200 --grade-limit 100 --judge-limit 50
py scripts/pipeline_orchestrator.py --dry-run                          # show config, no execution
py scripts/pipeline_orchestrator.py --no-thinking                      # faster judge
```

### Timing

| Metric | Sequential (current) | Parallel (orchestrator) |
|--------|---------------------|------------------------|
| First scored job | ~5 min | **~30s** |
| First graded job | ~5 min | **~15-20s** |
| First judged job | ~5 min | **~40-60s** |
| Wall clock (200 jobs) | ~8 min | **~5-6 min** |

**Files to create:**
```
scripts/pipeline_orchestrator.py            — ~450 LOC (larger than v1 estimate due to wrappers)
tests/unit/test_pipeline_orchestrator.py    — ~200 LOC
```

**Files to modify:** None. Existing scripts remain independently runnable.

---

## Execution Order

```
Plan A (3 days):
  Day 1: A1 (progress bar) + A2 (skeletons for 3 pages) + A6 (SummaryBar dedup)
  Day 2: A4 (coverage RPC) + A5 (match-feed sidecar) + A3 (simple route cache)
  Day 3: Integration testing + build verification + deploy

Plan B (1 day): Keyboard shortcuts — independent, ship anytime

Plan C (2 days): Pipeline orchestrator — Python-only, ship anytime
```

**Key ordering insight (from Opus review):** Coverage RPC (A4) and match-feed sidecar (A5) come BEFORE the route cache (A3). This way the cache layer is built against the final API shapes, not rewritten when APIs change.

---

## Total Scope

| | Files Created | Files Modified | New Deps | LOC |
|---|---|---|---|---|
| **Plan A** | 8 | 9 | 0 | ~500 |
| **Plan B** | 2 | 1 | 0 | ~180 |
| **Plan C** | 2 | 0 | 0 | ~650 |
| **Total** | **12** | **10** | **0** | **~1,330** |

v1 was 30 new + 23 modified + 1 dependency. **v2 is 60% fewer files, 40% less code, zero new dependencies.**

---

## Deferred to Future Initiatives

| Initiative | Why Deferred | Prerequisite |
|------------|-------------|--------------|
| Supabase Realtime subscriptions | High complexity (RLS migration, WebSocket, conflict resolution), low daily value for single user | Route cache (Plan A3) should be in place first |
| Jobs table virtualization | Only matters at `timeFilter: 'all'` (3000 rows). `@tanstack/react-virtual` already installed | Should ship with j/k keyboard nav |
| j/k list traversal shortcuts | Interdependent with virtualization (focus management differs between DOM table and virtual list) | Virtualization decision first |
| Secondary page skeletons | <500ms load times, infrequent visits. Route cache covers back-navigation. | Not needed if cache works |
| Analytics SSR conversion | Pages are deeply interactive client components; marginal ROI | Major architectural change |

---

## Risk Assessment

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| Skeleton layout shift | Medium | Low | Use identical CSS classes as real content; manual testing |
| Coverage RPC returns wrong values | Low | Medium | Formula matches client code exactly; test with known job IDs |
| Match-feed sidecar increases TTFB | Low | Low | Sidecar queries run in parallel after main query; ~60KB overhead |
| Pipeline orchestrator hidden deps | Medium | Medium | Wrapper functions handle all setup; test each wrapper independently |
| Route cache serves stale data | Low | Low | Short staleness windows (15-60s); always revalidates in background |

# Analytics Feature: 3-Agent Implementation Plan

**Feature:** Pipeline Analytics v1.0
**Agents:** 3 (parallel execution)
**Spec:** `analytics_spec_master.md`
**Repo:** youruser/job-search-agent

---

## Agent Assignments

| Agent | Scope | Language | Files Owned | Estimated LOC |
|-------|-------|----------|-------------|---------------|
| **Agent 1: Pipeline Backend** | Python pipeline changes + SQL migration | Python | `src/main.py`, `src/processing/filters.py`, `src/processing/scoring.py`, `src/storage/supabase_client.py`, `scripts/migration_analytics.sql`, `tests/` | ~300 |
| **Agent 2: Analytics Page** | New `/analytics` page + API routes + Recharts | TypeScript/React | `dashboard/src/app/analytics/`, `dashboard/src/app/api/analytics/`, `dashboard/src/lib/analytics.ts` | ~500 |
| **Agent 3: Jobs Page + Integration** | Jobs page summary bar/chips, nav update, end-to-end testing | TypeScript/React | `dashboard/src/app/page.tsx`, `dashboard/src/components/analytics/`, `dashboard/src/components/nav.tsx` | ~200 |

---

## Dependency Graph

```
Agent 1 (Pipeline)          Agent 2 (Analytics Page)       Agent 3 (Jobs Page + E2E)
========================    ========================       ========================

Step 1: SQL migration       Step 5: npm install            Step 6: Summary bar
   |    (source_stats col)     recharts                       + Source chips
   |                           |                               (client-side, no deps)
   v                           v                               |
Step 2: Per-source          Step 7: Create                     |
   counters in main.py        /analytics page                  |
   + fix jobs_new bug          (4 sections, API routes)        |
   |                           |                               |
   v                           |                               v
Step 3: Filter stats        Needs data from Agent 1 ------> Step 8: Add /analytics
   return dict                 to render real data             to nav.tsx
   |                           |                               |
   v                           |                               |
Step 4: Populate             Can build with empty           Step 9: Integration
   job_sources in Phase 5      state handling                  testing
   + scoring stats             (shows "No data yet")           (run pipeline, verify
                                                               everything connects)
```

**Key parallelism:** All 3 agents can start immediately. Agent 2 builds the analytics page with empty-state handling so it works before pipeline data exists. Agent 3's jobs page work uses existing `jobs` table data.

---

## File Ownership (Conflict Prevention)

### Agent 1 owns (Python only):
- `src/main.py` (modify)
- `src/processing/filters.py` (modify)
- `src/processing/scoring.py` (modify)
- `src/storage/supabase_client.py` (modify)
- `scripts/migration_analytics.sql` (create)
- `tests/unit/test_analytics_stats.py` (create)

### Agent 2 owns (new dashboard files):
- `dashboard/src/lib/analytics.ts` (create: color map, types, helpers)
- `dashboard/src/app/analytics/page.tsx` (create)
- `dashboard/src/app/api/analytics/sources/route.ts` (create)
- `dashboard/src/app/api/analytics/timeseries/route.ts` (create)
- `dashboard/src/app/api/analytics/funnel/route.ts` (create)

### Agent 3 owns (modify existing + new components):
- `dashboard/src/app/page.tsx` (modify: add summary bar + chips)
- `dashboard/src/components/analytics/summary-bar.tsx` (create)
- `dashboard/src/components/analytics/source-chips.tsx` (create)
- `dashboard/src/components/nav.tsx` (modify: add /analytics link)

### Shared dependency:
- `dashboard/src/lib/analytics.ts` is created by Agent 2 but imported by Agent 3
- If Agent 3 finishes first, inline the color map temporarily; Agent 2's version becomes the canonical one on merge
- Alternative: Agent 3 creates a minimal `dashboard/src/lib/source-colors.ts` and Agent 2 imports from it

---

## Merge Order

1. **Agent 1** merges first (pipeline changes are independent)
2. **Agent 3** merges second (jobs page changes, nav update)
3. **Agent 2** merges last (analytics page depends on Agent 3's nav update pattern, Agent 1's data)
4. Human runs SQL migration from Agent 1's script
5. Human triggers pipeline run to generate `source_stats` data
6. Verify analytics page renders with real data

---

## Testing Strategy

| Agent | Tests | How |
|-------|-------|-----|
| Agent 1 | Unit tests for stats collection, filter stats, scoring stats, URL normalization | `pytest tests/unit/test_analytics_stats.py` |
| Agent 2 | Manual: page renders, API routes return correct shape, charts render with mock data | `npm run dev`, visit `/analytics` |
| Agent 3 | Manual: summary bar shows correct counts, source chips render, nav link works | `npm run dev`, visit `/` |
| All | E2E: Agent 3 runs pipeline locally, verifies data flows to both dashboard pages | `python -m src.main` then check dashboard |

---

## SQL Migration (Run by Human Before Testing)

```sql
-- From Agent 1's scripts/migration_analytics.sql
ALTER TABLE pipeline_runs ADD COLUMN IF NOT EXISTS source_stats jsonb;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS is_seen boolean DEFAULT false;
```

---

## Success Criteria

After all 3 agents merge and one pipeline run completes:

1. **Jobs page** shows summary bar (active count, high-fit count, last run) and source chips
2. **Analytics page** (`/analytics`) shows:
   - Source Performance Table with real per-source data
   - Filter Funnel with actual stage counts
   - Jobs Over Time line chart
   - Fit Distribution by Source breakdown
3. **Pipeline runs** table has `source_stats` JSONB populated
4. **`jobs_new` bug** is fixed (no longer always 0)
5. **`job_sources`** table is populated after each run
6. **No regressions** in existing pipeline or dashboard functionality

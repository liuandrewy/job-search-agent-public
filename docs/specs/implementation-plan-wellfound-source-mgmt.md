# Implementation Plan: Wellfound Scraper + Source Parameter Management

**PRD:** `docs/specs/prd-wellfound-scraper-and-source-management.md`
**Date:** 2026-02-06
**Phases:** 5 (independently shippable)

---

## Phase 1: `source_parameters` Table + Seed Migration

**Goal:** Create the database foundation for all source configuration. After this phase, all existing hardcoded parameters are queryable from a single table.

**Shippable outcome:** Run `seed_source_parameters.py` and verify all 10 source groups appear in the table. Dashboard and pipeline are unaffected (no readers yet).

| # | Task | Files | Prerequisites | Complexity |
|---|------|-------|---------------|------------|
| 1.1 | Write SQL migration to create `source_parameters` table | `scripts/migration_source_parameters.sql` (create) | None | S |
| 1.2 | Write Python seed script that reads all hardcoded constants from the codebase and inserts them as rows | `scripts/seed_source_parameters.py` (create) | 1.1 (table must exist) | M |
| 1.3 | Create `source_parameters.py` reader module with `get_param(source, key, default)` function and caching | `src/utils/source_parameters.py` (create) | 1.1 | M |
| 1.4 | Add `.wellfound-cookies.json` and `*.har` to `.gitignore` | `.gitignore` (modify) | None | S |
| 1.5 | Verify: run seed script, then query the table to confirm all 10 source groups are populated | Manual verification | 1.1, 1.2 | S |

### Task Details

**1.1 — SQL migration**

Create `scripts/migration_source_parameters.sql`:
```sql
CREATE TABLE IF NOT EXISTS source_parameters (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    source TEXT NOT NULL,
    parameter_key TEXT NOT NULL,
    parameter_value JSONB NOT NULL,
    description TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by TEXT NOT NULL DEFAULT 'migration',
    CONSTRAINT unique_source_param UNIQUE (source, parameter_key)
);

CREATE INDEX IF NOT EXISTS idx_source_parameters_source ON source_parameters(source);
```

Run in Supabase SQL Editor.

**1.2 — Seed script**

Create `scripts/seed_source_parameters.py`. Must extract these parameters from the codebase (see PRD Section 6.2 for exact file paths and line numbers):

| Source | Keys to Seed | Value Source |
|--------|-------------|--------------|
| `greenhouse` | `enabled` | `true` (currently always on) |
| `lever` | `enabled` | `true` |
| `ashby` | `enabled` | `true` |
| `workday` | `enabled`, `timeout`, `page_size` | `src/config.py:36`, `src/discovery/workday.py:21,68` |
| `builtin` | `enabled`, `company_discovery_enabled`, `max_pages`, `request_delay`, `request_timeout`, `base_url` | `src/config.py:32-33`, `src/discovery/builtin.py:22-27` |
| `indeed` | `enabled`, `search_queries`, `location`, `max_pages_per_query`, `browser_type`, `headless`, `fromage` | `src/main.py:36-37,274-278`, `src/discovery/indeed.py:35-44,73` |
| `wellfound` | `enabled`, `search_paths`, `request_delay`, `request_timeout` | `src/config.py:29`, `src/discovery/wellfound.py:52-63` |
| `yc` | `enabled`, `algolia_app_id`, `staleness_days`, `location_keywords`, `industry_keywords`, `request_delay` | `src/config.py:39-42`, `src/discovery/yc_companies.py:32-45` |
| `global_filters` | `local_patterns`, `remote_patterns`, `non_us_indicators`, `title_exclude_substrings`, `title_include_primary`, `title_include_desperate` | `src/processing/filters.py:15-116` |
| `scoring` | `batch_size`, `llm_timeout` | `src/processing/scoring.py:16`, `src/llm/client.py:20` |

The script should:
- Connect to Supabase using existing `src/config.py` credentials
- Upsert (on conflict `source, parameter_key`) so it's safe to re-run
- Print a summary of rows inserted/updated

**1.3 — Reader module**

Create `src/utils/source_parameters.py`:
```python
def get_param(source: str, key: str, default=None):
    """Read a parameter from source_parameters table, with in-memory cache and fallback."""
```

- Cache params per source on first read (invalidate after 5 minutes or on explicit `clear_cache()`)
- Log a warning when falling back to default
- Return the JSONB value deserialized (the caller gets a Python object: str, list, dict, bool, int)

**1.4 — Gitignore updates**

Add these patterns:
```
.wellfound-cookies.json
*.har
```

---

## Phase 2: Wellfound Scraper Core

**Goal:** A standalone script that authenticates with Wellfound, fetches job listings, and outputs them to stdout or a local file.

**Shippable outcome:** Run `python scripts/wellfound_scraper.py --dry-run` with valid cookies and see Wellfound job listings printed to console.

**BLOCKER:** Before starting this phase, Andrew must complete the HAR capture (see below). The GraphQL query structure, required cookies, pagination model, and CSRF requirements are unknown until captured.

### Manual Prerequisite: HAR Capture

Andrew needs to capture Wellfound's actual GraphQL requests from his browser. Full instructions in PRD Appendix B. Summary:

1. Open Chrome DevTools Network tab (filter: Fetch/XHR)
2. Navigate to `https://wellfound.com/role/l/strategy-operations/austin` while logged in
3. Scroll down to trigger pagination / lazy loading
4. Click into 2-3 job listings
5. Look for `/graphql` requests
6. For each request, record: URL, headers (Cookie, X-CSRF-Token), request body (GraphQL query + variables), response body shape
7. **Alternative:** Right-click Network tab -> "Save all as HAR with content" -> save as `wellfound-capture.har` in project root

**What we need from the capture:**
- Required cookie names (which cookies are sent with GraphQL requests)
- GraphQL operation name, query text, and variables schema
- Pagination mechanism (cursor-based? page numbers? offset?)
- Response schema (fields per job listing)
- CSRF token header name and source

| # | Task | Files | Prerequisites | Complexity |
|---|------|-------|---------------|------------|
| 2.1 | Create cookie storage module: load/save/validate cookies from `.wellfound-cookies.json` | `src/discovery/wellfound_cookies.py` (create) | HAR capture complete | S |
| 2.2 | Create cookie validation function: make lightweight authenticated request, return valid/expired | `src/discovery/wellfound_cookies.py` (modify) | 2.1 | S |
| 2.3 | Create interactive cookie refresh flow: print instructions, prompt for values, save | `src/discovery/wellfound_cookies.py` (modify) | 2.1 | M |
| 2.4 | Create Claude for Chrome prompt generator (`--generate-chrome-prompt`) | `src/discovery/wellfound_cookies.py` (modify) | 2.1, HAR capture | S |
| 2.5 | Create GraphQL query module: construct authenticated request, send, handle errors | `src/discovery/wellfound_graphql.py` (create) | HAR capture complete | L |
| 2.6 | Create response parser: extract job listings from GraphQL response, handle pagination | `src/discovery/wellfound_graphql.py` (modify) | 2.5, HAR capture | L |
| 2.7 | Create job normalizer: map GraphQL response fields to pipeline's raw job dict schema (reuse `_transform_apollo_job` logic from `src/discovery/wellfound.py:268-387`) | `src/discovery/wellfound_graphql.py` (modify) | 2.6 | M |
| 2.8 | Create CLI entry point with argparse: `--dry-run`, `--validate-cookies`, `--generate-chrome-prompt`, `--ingest-only` | `scripts/wellfound_scraper.py` (create) | 2.1-2.7 | M |
| 2.9 | Test: run `--validate-cookies` and `--dry-run` against live Wellfound with real cookies | Manual testing | 2.8 | M |
| 2.10 | Write unit tests for response parsing and job normalization (use fixture data from HAR) | `tests/unit/test_wellfound_graphql.py` (create) | 2.6, 2.7 | M |

### Notes on Reuse

The existing `src/discovery/wellfound.py` contains significant reusable code:

| Function | Lines | Reuse Strategy |
|----------|-------|---------------|
| `_extract_from_next_data()` | 170-215 | Import directly for `__NEXT_DATA__` fallback path |
| `_parse_apollo_state()` | 218-265 | Import directly if response uses Apollo cache format |
| `_transform_apollo_job()` | 268-387 | Refactor into shared utility; core normalization logic |
| `_transform_job_listing()` | 390-480 | Import as alternative transform |
| `WellfoundBlockedError` | 103-113 | Import directly |

The new `wellfound_graphql.py` should import these functions rather than duplicating them. If the GraphQL response uses a different shape than `__NEXT_DATA__`, write a new parser but reuse the normalization/transform layer.

---

## Phase 3: Pipeline Integration

**Goal:** Wellfound jobs written to the database, filtered, scored, and visible in the dashboard.

**Shippable outcome:** Run `python scripts/wellfound_scraper.py` (full mode), then check the dashboard — Wellfound jobs appear with fit scores and `source='wellfound'`.

| # | Task | Files | Prerequisites | Complexity |
|---|------|-------|---------------|------------|
| 3.1 | Add pipeline run creation to the CLI script: `db.create_pipeline_run()` at start, `db.complete_pipeline_run()` at end | `scripts/wellfound_scraper.py` (modify) | Phase 2 complete | S |
| 3.2 | Write raw jobs to `raw_jobs` table via `db.save_raw_jobs(run_id, jobs)` | `scripts/wellfound_scraper.py` (modify) | 3.1 | S |
| 3.3 | Call `deduplicate_jobs()` then `apply_hard_filters_with_stats()` on fetched jobs | `scripts/wellfound_scraper.py` (modify) | 3.1 | S |
| 3.4 | Upsert filtered jobs to `jobs` table via `db.upsert_job(job)` for each filtered job | `scripts/wellfound_scraper.py` (modify) | 3.3 | S |
| 3.5 | Link raw to canonical via `db.link_run_raw_to_canonical(run_id)` | `scripts/wellfound_scraper.py` (modify) | 3.4 | S |
| 3.6 | Call `score_unscored_jobs_in_db(run_id)` unless `--ingest-only` flag is set | `scripts/wellfound_scraper.py` (modify) | 3.4 | S |
| 3.7 | Record source stats in `source_stats` JSONB on the pipeline run | `scripts/wellfound_scraper.py` (modify) | 3.1 | S |
| 3.8 | Read search parameters from `source_parameters` table (via `get_param()`) with fallback to hardcoded defaults | `scripts/wellfound_scraper.py` (modify) | Phase 1 complete | S |
| 3.9 | End-to-end test: run full scraper, verify jobs in dashboard with correct source, fit scores, and run stats | Manual testing | 3.1-3.8 | M |
| 3.10 | Log errors to `pipeline_errors` table via `db.log_pipeline_error()` for any failures during scraping | `scripts/wellfound_scraper.py` (modify) | 3.1 | S |

---

## Phase 4: Dashboard Source Management Page

**Goal:** A new `/sources` page on the dashboard that displays and allows editing of all source parameters.

**Shippable outcome:** Navigate to `/sources` in the dashboard, see all source parameters grouped by source, edit a value, and confirm the change persists in the database.

| # | Task | Files | Prerequisites | Complexity |
|---|------|-------|---------------|------------|
| 4.1 | Create API route `GET /api/sources` — reads all `source_parameters` rows, groups by source | `dashboard/src/app/api/sources/route.ts` (create) | Phase 1 complete (table + seed) | M |
| 4.2 | Create API route `PUT /api/sources` — updates a single parameter value by ID, validates input, sets `updated_by='dashboard'` | `dashboard/src/app/api/sources/route.ts` (modify) | 4.1 | M |
| 4.3 | Create API route `GET /api/sources/stats` — reads latest `pipeline_runs.source_stats` JSONB, returns per-source stats | `dashboard/src/app/api/sources/stats/route.ts` (create) | None | S |
| 4.4 | Create API route `GET /api/sources/errors` — reads recent `pipeline_errors` grouped by source (last 24h) | `dashboard/src/app/api/sources/errors/route.ts` (create) | None | S |
| 4.5 | Create `SourceCard` component: displays one source's parameters, enable/disable toggle, last run stats, last error | `dashboard/src/components/source-card.tsx` (create) | 4.1-4.4 | L |
| 4.6 | Create `ArrayEditorModal` component: modal for editing array values (add/remove/reorder items) | `dashboard/src/components/array-editor-modal.tsx` (create) | None | M |
| 4.7 | Create `/sources` page: source selector tabs, renders SourceCards, handles save/cancel state | `dashboard/src/app/sources/page.tsx` (create) | 4.5, 4.6 | L |
| 4.8 | Add `/sources` to navigation sidebar | `dashboard/src/components/nav.tsx` (modify: add to `navItems` array at line 7-15) | 4.7 | S |
| 4.9 | Build and deploy: `cd dashboard && npm run build`, verify on Vercel | Manual | 4.1-4.8 | S |
| 4.10 | Test: edit a parameter on the dashboard, verify it persists in DB, verify pipeline reads the new value on next run | Manual testing | 4.9 | M |

### Component Design Notes

**SourceCard** should follow the existing pattern from `/settings/page.tsx`:
- `'use client'` directive
- `bg-white rounded-lg border p-4` card container
- `useState` for edit mode, `useEffect` for initial fetch
- Save button: `bg-blue-600 text-white`, disabled during save with `Loader2` spinner
- Error display: `bg-red-50` banner with error text
- Stats display: `text-xs text-gray-400` helper text

**ArrayEditorModal** should support:
- List of string items with delete button (X icon) per item
- Text input + "Add" button at bottom
- "Save" and "Cancel" buttons
- Optional: drag-to-reorder (nice-to-have, not required)

**Source tabs** can use a simple button group (not a library — match the filter chips pattern from the jobs page):
- `All | Greenhouse | Lever | Ashby | Workday | BuiltIn | Indeed | Wellfound | YC | Filters | Scoring`

---

## Phase 5: Pipeline Refactor to Database-Backed Config

**Goal:** The pipeline reads all configurable parameters from the `source_parameters` table instead of hardcoded constants, with fallback logging.

**Shippable outcome:** Pipeline runs normally, logs show "Reading from source_parameters" for each source, and editing a parameter on the dashboard changes pipeline behavior on the next run.

| # | Task | Files | Prerequisites | Complexity |
|---|------|-------|---------------|------------|
| 5.1 | Update BuiltIn fetch: read `max_pages`, `request_delay`, `request_timeout`, `base_url` from DB via `get_param()` | `src/discovery/builtin.py` (modify), `src/main.py` (modify call at line 234) | Phase 1 complete | M |
| 5.2 | Update Indeed invocation: read `search_queries`, `location`, `max_pages_per_query`, `browser_type`, `headless` from DB | `src/main.py` (modify lines 36-37, 274-278) | Phase 1 complete | M |
| 5.3 | Update YC discovery: read `staleness_days`, `location_keywords`, `industry_keywords` from DB | `src/discovery/yc_companies.py` (modify), `src/config.py` (modify) | Phase 1 complete | M |
| 5.4 | Update Workday: read `timeout`, `page_size` from DB | `src/discovery/workday.py` (modify) | Phase 1 complete | S |
| 5.5 | Update global filters: read `title_exclude_substrings`, `title_include_primary`, `title_include_desperate`, `local_patterns`, `remote_patterns`, `non_us_indicators` from DB | `src/processing/filters.py` (modify) | Phase 1 complete | L |
| 5.6 | Update scoring: read `batch_size` from DB | `src/processing/scoring.py` (modify) | Phase 1 complete | S |
| 5.7 | Update LLM client: read `llm_timeout` from DB | `src/llm/client.py` (modify) | Phase 1 complete | S |
| 5.8 | Add enable/disable checks: for each source in `src/main.py`, read `enabled` param from DB before fetching | `src/main.py` (modify) | Phase 1 complete | M |
| 5.9 | Add fallback logging: when `get_param()` returns default, log `"WARNING: Reading {source}.{key} from hardcoded default — not found in source_parameters"` | `src/utils/source_parameters.py` (already built in 1.3) | 1.3 | S |
| 5.10 | Verify: run full pipeline, check logs for "Reading from source_parameters" messages, confirm no regressions | Manual testing + `py -m pytest tests/unit/ -v` | 5.1-5.9 | M |
| 5.11 | Remove hardcoded constants from source files once DB is confirmed as source of truth | All modified source files | 5.10 verification passes | M |

### Refactor Strategy

Each source's refactor follows this pattern:

```python
# BEFORE (hardcoded)
MAX_PAGES = 10

# AFTER (database-backed with fallback)
from src.utils.source_parameters import get_param

MAX_PAGES = get_param('builtin', 'max_pages', default=10)
```

For module-level constants used in `filters.py`, the pattern is:
```python
# Read at module import time (cached for 5 min by get_param)
EXCLUDE_TITLE_SUBSTRINGS = get_param('global_filters', 'title_exclude_substrings', default=[
    'engineer', 'developer', ...  # keep existing list as default
])
```

**Important:** Do NOT remove the hardcoded defaults until Phase 5.10 confirms everything works. The defaults serve as the safety net.

---

## Dependency Graph

```
Phase 1: source_parameters table
   |
   +---> Phase 2: Wellfound scraper core [BLOCKED on HAR capture]
   |        |
   |        +---> Phase 3: Pipeline integration
   |
   +---> Phase 4: Dashboard source management page
   |
   +---> Phase 5: Pipeline refactor to DB config
```

- Phases 2, 4, and 5 can all start once Phase 1 is complete
- Phase 3 requires Phase 2 to be complete
- Phase 2 is additionally blocked on the HAR capture prerequisite
- Phases 4 and 5 are independent of each other and of Phase 2/3

**Recommended execution order for maximum parallelism:**
1. Phase 1 (foundation) — do first
2. Phase 4 (dashboard) + Phase 5 (refactor) — can run in parallel
3. [Andrew does HAR capture]
4. Phase 2 (scraper core) — unblocked after HAR capture
5. Phase 3 (integration) — after Phase 2

---

## Risk Register

| Risk | Likelihood | Impact | Mitigation |
|------|-----------|--------|------------|
| Wellfound GraphQL API changes shape | Medium | High | Reuse `__NEXT_DATA__` as fallback; version-pin the expected response schema |
| Cookies expire faster than expected | Low | Medium | Cookie validation on every run; guided refresh takes <90s |
| DataDome blocks authenticated requests too | Low | High | Fall back to `__NEXT_DATA__` parsing of server-rendered pages |
| `source_parameters` table breaks existing pipeline | Low | High | Fallback to hardcoded defaults; don't remove defaults until 5.10 verified |
| Dashboard build breaks on Vercel | Medium | Low | Run `npm run build` locally before pushing; fix iteratively |

---

## Estimated Effort

| Phase | Tasks | Complexity | Notes |
|-------|-------|-----------|-------|
| Phase 1 | 5 | S-M | Straightforward SQL + Python. Can be done in one session. |
| Phase 2 | 10 | S-L | Largest phase. GraphQL reverse-engineering is the hard part. Blocked on HAR capture. |
| Phase 3 | 10 | S-M | Mostly glue code — calling existing pipeline functions. |
| Phase 4 | 10 | S-L | Dashboard page with CRUD. Follows existing patterns. |
| Phase 5 | 11 | S-L | Systematic refactor. filters.py is the most complex (large constant arrays). |

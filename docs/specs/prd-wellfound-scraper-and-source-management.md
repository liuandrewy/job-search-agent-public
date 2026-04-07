# PRD: Wellfound Authenticated Scraper & Source Parameter Management

**Status:** Planning Complete
**Author:** Andrew (via Claude)
**Date:** 2026-02-06
**Target Implementation:** Claude Code

---

## 1. Context

The job discovery pipeline currently scrapes 267+ companies across Greenhouse, Lever, Ashby, Workday, BuiltIn, Indeed, and Wellfound. Wellfound is currently broken: direct HTTP requests from Railway's datacenter IPs are immediately blocked by DataDome's anti-bot system (403 on first request).

Research shows that Wellfound's frontend is a Next.js app powered by Apollo GraphQL. When authenticated as a logged-in user, the GraphQL API can be accessed directly without triggering DataDome's public-facing protections. This PRD describes a standalone, manually-triggered Wellfound scraper that uses authenticated session cookies to query Wellfound's GraphQL endpoint, then feeds discovered jobs into the existing pipeline for filtering, scoring, and analytics.

Additionally, source parameters (search queries, company lists, board slugs, location filters, etc.) are currently scattered across hardcoded configs, environment variables, and database rows with no unified visibility. This PRD also covers a dashboard management page that provides a single view of all source parameters across every pipeline source.

---

## 2. Goals

1. Restore Wellfound as a functioning job discovery source using authenticated API access
2. Design for manual execution (not cron-scheduled) with minimal friction
3. Feed Wellfound results into the existing pipeline's filtering, scoring, and persistence flow
4. Provide a dashboard page where all source parameters are visible and editable
5. Keep cookie refresh workflow as low-friction as possible (hybrid: automatic detection of expired cookies with guided manual refresh)

## 3. Non-Goals

1. Bypassing DataDome programmatically (no headless browsers, no proxy infrastructure)
2. Automating Wellfound login (login page is also DataDome-protected)
3. Running Wellfound scraping on a cron/scheduled basis
4. Replacing the existing pipeline orchestration; this is an additive source

---

## 4. Architecture Overview

### 4.1 Wellfound Scraper (Standalone Script)

```
[Manual Trigger]
    -> Script checks cookie validity
    -> If expired: prints guided refresh instructions + validation
    -> If valid: queries Wellfound GraphQL API
    -> Parses job listings from Apollo state / GraphQL responses
    -> Normalizes to pipeline's raw job schema
    -> Writes to pipeline's database (same tables as other sources)
    -> Triggers filtering + scoring on new Wellfound jobs only
    -> Prints summary stats
```

### 4.2 Source Parameter Management (Dashboard Page)

```
[Dashboard UI]
    -> Reads source configs from database
    -> Displays parameters grouped by source
    -> Allows inline editing of search queries, slugs, toggles
    -> Writes changes back to database
    -> Pipeline reads from database on next run
```

---

## 5. Wellfound Scraper: Detailed Design

### 5.1 Authentication Strategy

**Cookie-based session auth.** The script uses cookies from a real browser session to authenticate against Wellfound's API. No programmatic login.

**Required cookies (to be confirmed during implementation):**
- `cf_clearance` (Cloudflare/DataDome clearance token)
- Session/auth cookies (likely `_wellfound_session`, JWT tokens, or similar)
- Any CSRF tokens required for GraphQL POST requests

**Storage:** Cookies are stored in a local config file (e.g., `.wellfound-cookies.json`) or in the pipeline's database in a `source_credentials` table. The file should be gitignored.

### 5.2 Cookie Refresh Flow

On every run, the script first validates cookies by making a lightweight authenticated request (e.g., fetch the user's profile or a known search page).

**If cookies are valid:** Proceed to scraping. No user interaction needed.

**If cookies are expired/invalid (403 or redirect to login):**

1. Script prints a clear, numbered checklist:
   ```
   Wellfound cookies expired. Refresh required (~60 seconds).

   1. Open: https://wellfound.com/role/l/strategy-operations/austin
   2. Log in if prompted
   3. Open DevTools -> Application -> Cookies -> wellfound.com
   4. Copy the values for these cookies:
      - cf_clearance
      - [other required cookie names]
   5. Paste below when prompted, or save to .wellfound-cookies.json

   Alternatively, run with --generate-chrome-prompt to get a Claude
   for Chrome prompt that extracts cookies automatically.
   ```

2. **Interactive mode:** Script prompts for each cookie value, validates format, confirms connectivity, and saves.

3. **Claude for Chrome mode (`--generate-chrome-prompt`):** Script outputs a pre-written prompt that instructs Claude for Chrome to navigate to Wellfound, extract the required cookies from the browser's cookie store, and format them as JSON. The user copies this output, pastes it into Claude for Chrome, and pastes back the resulting JSON.

4. **Direct file mode:** User can also manually edit `.wellfound-cookies.json` and re-run.

After any refresh method, the script re-validates before proceeding.

### 5.3 Data Extraction

**Approach:** Reverse-engineer Wellfound's GraphQL API.

Wellfound's frontend is built on Next.js with Apollo Client. Job search data is available via:

1. **Server-rendered pages:** Job data is embedded in `<script id="__NEXT_DATA__">` as Apollo cache state. Fetching a search URL with valid cookies returns HTML containing the full GraphQL response.

2. **Direct GraphQL endpoint:** Wellfound exposes a `/graphql` endpoint that accepts Apollo-style queries. With valid session cookies + CSRF headers, the script can POST queries directly.

**Preferred approach: Direct GraphQL if discoverable, fall back to `__NEXT_DATA__` parsing.**

**Existing `__NEXT_DATA__` parser (reusable):** The current Wellfound scraper at `src/discovery/wellfound.py:170-265` already implements robust `__NEXT_DATA__` parsing via `_extract_from_next_data()` and `_parse_apollo_state()`. These functions handle Apollo cache's flat key-value structure with `__typename` entries, resolve company references by ID, and extract job listings. This code can be reused directly for the authenticated scraper's fallback path.

Implementation steps:
1. Inspect Wellfound's network requests during a job search to capture the exact GraphQL query, variables, and headers
2. Replicate the request with session cookies
3. Parse the response for job nodes
4. Handle pagination (cursor-based or page-number-based, depending on their API)

**Data to extract per job:**
- Job ID (Wellfound's internal ID, used as external_id)
- Title
- Company name + company ID
- Location(s)
- Remote status
- Job type (full-time, contract, etc.)
- Compensation range (salary + equity if available)
- Description (full text if available, summary otherwise)
- Posted date
- Application URL
- Skills/requirements tags

### 5.4 Search Parameters

Search queries define what the script fetches. These should be stored in the database (same `source_parameters` table used by the management dashboard) and configurable via the dashboard.

**Default search parameters (from existing `src/discovery/wellfound.py:52-59`):**

| Parameter | Default Value |
|-----------|--------------|
| Search paths | `/role/l/strategy-operations/austin`, `/role/l/operations/austin`, `/role/l/business-operations/austin`, `/role/l/chief-of-staff/austin`, `/role/l/strategy-operations/united-states`, `/role/l/chief-of-staff/united-states` |
| Include remote | `true` |
| Job types | `full-time` |
| Max pages per query | `5` |
| Request delay | `3.0` seconds |

The script reads these from the database at runtime. If no database config exists, it falls back to hardcoded defaults and logs a warning.

### 5.5 Pipeline Integration

Wellfound jobs must flow through the same pipeline stages as all other sources.

**Normalization:** The script maps Wellfound's data model to the pipeline's actual table schemas.

#### Raw Jobs Table (`raw_jobs` — `scripts/schema.sql:53-68`)

Jobs are first written to `raw_jobs` via `SupabaseClient.save_raw_jobs()` (`src/storage/supabase_client.py:223`). The mapping from Wellfound fields to `raw_jobs` columns:

| `raw_jobs` Column | Type | Wellfound Source |
|-------------------|------|-----------------|
| `run_id` | UUID | Pipeline run ID (created by script) |
| `source` | VARCHAR(100) | `"wellfound"` |
| `title` | VARCHAR(500) | Job title |
| `apply_url` | TEXT | `https://wellfound.com/company/{slug}/jobs/{job_id}` |
| `snippet` | TEXT | Description snippet (first 500 chars, HTML stripped) |
| `company_token` | TEXT | `"wellfound"` (no per-company token for this source) |
| `external_id` | TEXT | Wellfound job ID |
| `raw_data` | JSONB | Full raw payload including `_wellfound_equity`, `_wellfound_company_stage` |
| `department` | TEXT | Department if available |
| `posted_at` | TIMESTAMPTZ | `liveStartAt` timestamp |
| `employment_type` | TEXT | Job type (full-time, contract, etc.) |
| `is_remote` | BOOLEAN | Remote status |

#### Canonical Jobs Table (`jobs` — `scripts/schema.sql:79-119`)

After filtering, jobs are upserted to `jobs` via `SupabaseClient.upsert_job()` (`src/storage/supabase_client.py:313`). The mapping:

| `jobs` Column | Type | Wellfound Source |
|---------------|------|-----------------|
| `canonical_url` | TEXT (UNIQUE) | Normalized apply_url via `normalize_url()` |
| `title` | VARCHAR(500) | Job title |
| `company_name` | TEXT | Company name |
| `company_id` | UUID | Resolved via `resolve_company_id()` (token or name match) |
| `location` | TEXT | Location string(s) |
| `description_snippet` | TEXT | Description snippet |
| `posted_at` | TIMESTAMPTZ | Posting date |
| `source` | VARCHAR(100) | `"wellfound"` |
| `external_id` | TEXT | Wellfound job ID |
| `employment_type` | TEXT | Job type |
| `is_remote` | BOOLEAN | Remote status |
| `salary_min` | INTEGER | Salary range minimum |
| `salary_max` | INTEGER | Salary range maximum |
| `salary_currency` | VARCHAR(10) | `"USD"` |
| `salary_text` | TEXT | Display salary text |
| `role_tier` | VARCHAR(20) | `"primary"` or `"desperate"` (set by title filter) |
| `fit_category` | VARCHAR(50) | Set by LLM scoring (initially NULL) |

**Post-ingestion pipeline functions:** After writing raw jobs, the script calls these existing functions directly:

| Step | Function | File | Line |
|------|----------|------|------|
| Deduplication | `deduplicate_jobs(jobs)` | `src/processing/deduplication.py` | 28 |
| Location filter | `filter_by_location(jobs)` | `src/processing/filters.py` | 119 |
| Title exclusion | `filter_by_title_exclusion(jobs)` | `src/processing/filters.py` | 153 |
| Title inclusion | `filter_by_title_inclusion(jobs)` | `src/processing/filters.py` | 182 |
| All filters combined | `apply_hard_filters_with_stats(jobs)` | `src/processing/filters.py` | 220 |
| Save raw jobs | `db.save_raw_jobs(run_id, jobs)` | `src/storage/supabase_client.py` | 223 |
| Upsert canonical job | `db.upsert_job(job)` | `src/storage/supabase_client.py` | 313 |
| Link raw to canonical | `db.link_run_raw_to_canonical(run_id)` | `src/storage/supabase_client.py` | 430 |
| LLM scoring | `score_unscored_jobs_in_db(run_id)` | `src/processing/scoring.py` | 19 |
| Token extraction | `extract_and_save_new_tokens(jobs, db)` | `src/utils/token_extractor.py` | (imported in main.py:33) |
| Complete run | `db.complete_pipeline_run(run_id, stats, source_stats)` | `src/storage/supabase_client.py` | 100 |

**Recommended flow for the standalone script:**
```python
# 1. Create a pipeline run
run_id = db.create_pipeline_run()

# 2. Fetch Wellfound jobs (authenticated GraphQL)
wellfound_jobs = fetch_wellfound_authenticated(cookies, search_paths)

# 3. Deduplication
deduped = deduplicate_jobs(wellfound_jobs)

# 4. Hard filters (location + title two-pass)
filter_result = apply_hard_filters_with_stats(deduped)
filtered_jobs = filter_result['passed']

# 5. Persist
db.save_raw_jobs(run_id, wellfound_jobs)  # All raw for audit
for job in filtered_jobs:
    db.upsert_job(job)
db.link_run_raw_to_canonical(run_id)

# 6. Score (unless --ingest-only)
scoring_stats = score_unscored_jobs_in_db(run_id)

# 7. Complete run
db.complete_pipeline_run(run_id, stats, source_stats)
```

The script should accept a `--ingest-only` flag that skips filtering/scoring (just writes raw jobs) for cases where the user wants to defer processing to the next cron run.

### 5.6 CLI Interface

```
python scripts/wellfound_scraper.py                    # Full run: fetch, ingest, filter, score
python scripts/wellfound_scraper.py --ingest-only      # Fetch and save raw jobs only
python scripts/wellfound_scraper.py --validate-cookies  # Just check if cookies are still valid
python scripts/wellfound_scraper.py --generate-chrome-prompt  # Output Claude for Chrome prompt
python scripts/wellfound_scraper.py --dry-run          # Fetch and display jobs without saving
```

### 5.7 Error Handling

| Scenario | Behavior |
|----------|----------|
| Cookies expired | Print refresh instructions, exit with code 1 |
| GraphQL schema changed | Log error with raw response, exit with code 2 |
| Rate limited (429) | Exponential backoff, max 3 retries, then exit |
| Partial page failure | Continue with remaining pages, log failures |
| No jobs found | Log warning (may indicate auth issue), exit 0 |
| Database connection failure | Log error, optionally dump results to local JSON |

---

## 6. Source Parameter Management Dashboard

### 6.1 Data Model

All source parameters should live in a single database table (or a small set of related tables) that the pipeline reads at runtime.

**Proposed schema: `source_parameters`**

| Column | Type | Description |
|--------|------|-------------|
| `id` | UUID | Primary key |
| `source` | TEXT | Source identifier (e.g., `greenhouse`, `lever`, `wellfound`, `builtin`, `indeed`) |
| `parameter_key` | TEXT | Parameter name (e.g., `board_slugs`, `search_queries`, `location_filter`, `enabled`) |
| `parameter_value` | JSONB | Parameter value (supports strings, arrays, objects) |
| `description` | TEXT | Human-readable description of what this parameter does |
| `updated_at` | TIMESTAMPTZ | Last modification timestamp |
| `updated_by` | TEXT | Who changed it (`dashboard`, `migration`, `manual`) |

**Seed data migration:** A migration script should read existing hardcoded parameters from the codebase and populate this table, so the dashboard starts pre-populated.

### 6.2 Parameters by Source (Grounded in Codebase Audit)

Below are the actual parameter groups, confirmed against the codebase. Each entry documents where the parameter currently lives and what the seed migration must extract.

**Greenhouse** (Database-driven, no hardcoded params to migrate)
- Board tokens: Read from `companies` table where `ats_provider='greenhouse'` (`src/main.py:139`)
- `enabled`: Always on (no feature flag in `src/config.py`); add `enabled` param for dashboard toggle
- Source key in pipeline: `greenhouse_api`
- API endpoint: `https://boards-api.greenhouse.io/v1/boards/{token}/jobs` (`src/discovery/greenhouse.py:27`)

**Lever** (Database-driven, no hardcoded params to migrate)
- Board tokens: Read from `companies` table where `ats_provider='lever'` (`src/main.py:140`)
- `enabled`: Always on; add `enabled` param
- Source key: `lever_api`
- API endpoint: `https://api.lever.co/v0/postings/{token}` (`src/discovery/lever.py:26`)

**Ashby** (Database-driven, no hardcoded params to migrate)
- Board tokens: Read from `companies` table where `ats_provider='ashby'` (`src/main.py:141`)
- `enabled`: Always on; add `enabled` param
- Source key: `ashby_api`
- API endpoint: `https://jobs.ashbyhq.com/{token}` (`src/discovery/ashby.py:34`)

**Workday** (Database-driven + feature flag)
- Board tokens: Read from `companies` table where `ats_provider='workday'` (`src/main.py:142`)
- `enabled`: `WORKDAY_ENABLED` env var (`src/config.py:36`), default `true`
- `timeout`: `WORKDAY_TIMEOUT = 15` seconds (`src/discovery/workday.py:21`)
- `page_size`: `20` per request (`src/discovery/workday.py:68-73`)
- Source key: `workday_api`

**BuiltIn** (Hardcoded constants)
- `base_url`: `https://www.builtinaustin.com` (`src/discovery/builtin.py:22`)
- `max_pages`: `10` default, called with `5` from main.py (`src/discovery/builtin.py:27`, `src/main.py:234`)
- `request_delay`: `1.5` seconds (`src/discovery/builtin.py:25`)
- `request_timeout`: `15` seconds (`src/discovery/builtin.py:26`)
- `enabled`: `BUILTIN_ENABLED` env var (`src/config.py:32`), default `true`
- `company_discovery_enabled`: `BUILTIN_COMPANY_DISCOVERY_ENABLED` env var (`src/config.py:33`)
- Source key: `builtin`

**Indeed** (Hardcoded constants + main.py call args)
- `search_queries`: 8 queries hardcoded at `src/discovery/indeed.py:35-44`:
  - `"strategy operations"`, `"business operations manager"`, `"chief of staff"`, `"strategic initiatives"`, `"operations strategy"`, `"bizops"`, `"corporate strategy"`, `"business strategy manager"`
- `location`: `"Austin, TX"` (passed from `src/main.py:275`)
- `max_pages_per_query`: `2` (`src/main.py:37` as `INDEED_MAX_PAGES_PER_QUERY`)
- `browser_type`: `"firefox"` (hardcoded in `src/main.py:278`)
- `headless`: `True` (hardcoded in `src/main.py:277`)
- `fromage`: `14` (jobs from last 14 days, `src/discovery/indeed.py:73-74`)
- `enabled`: `ENABLE_INDEED = True` (hardcoded in `src/main.py:36`, not in config.py)
- Source key: `indeed`

**Wellfound** (Hardcoded constants + env var flag)
- `search_paths`: 6 paths at `src/discovery/wellfound.py:52-59`:
  - `/role/l/strategy-operations/austin`, `/role/l/operations/austin`, `/role/l/business-operations/austin`, `/role/l/chief-of-staff/austin`, `/role/l/strategy-operations/united-states`, `/role/l/chief-of-staff/united-states`
- `request_delay`: `3.0` seconds (`src/discovery/wellfound.py:62`)
- `request_timeout`: `15` seconds (`src/discovery/wellfound.py:63`)
- `enabled`: `WELLFOUND_ENABLED` env var (`src/config.py:29`), default `true`
- Source key: `wellfound`

**YC Discovery** (Env vars + hardcoded keywords)
- `algolia_app_id`: `YC_ALGOLIA_APP_ID` env var, default `'45BWZJ1SGC'` (`src/config.py:41`)
- `algolia_api_key`: `YC_ALGOLIA_API_KEY` env var (`src/config.py:42`)
- `algolia_index`: `'YCCompany_production'` (`src/discovery/yc_companies.py:32`)
- `staleness_days`: `YC_STALENESS_DAYS` env var, default `7` (`src/config.py:40`)
- `location_keywords`: `['austin', 'texas', 'tx', 'remote']` (`src/discovery/yc_companies.py:35`)
- `industry_keywords`: `['saas', 'enterprise', 'b2b', 'fintech', 'ai', ...]` (`src/discovery/yc_companies.py:36-39`)
- `request_delay`: `1.5` seconds (`src/discovery/yc_companies.py:45`)
- `enabled`: `YC_DISCOVERY_ENABLED` env var (`src/config.py:39`), default `true`
- Source key: `yc_discovered`

**Global Filters** (Hardcoded constants in `src/processing/filters.py`)
- `local_patterns`: `['austin', 'texas']` (line 15)
- `remote_patterns`: `['remote', 'anywhere']` (line 18)
- `non_us_indicators`: 35 country/region strings (lines 21-30)
- `title_exclude_substrings`: 74 keywords (lines 35-74)
- `title_include_primary`: 18 keywords (lines 83-89)
- `title_include_desperate`: 16 keywords (lines 95-116)

**Scoring** (Constants in `src/processing/scoring.py` and `src/llm/client.py`)
- `batch_size`: `20` (`src/processing/scoring.py:16`)
- `model`: `LLM_MODEL` env var, default `'kimi-k2.5'` (`src/config.py:21`) — actually using `gemini-2.0-flash` via env
- `llm_timeout`: `60` seconds (`src/llm/client.py:20`)
- `llm_base_url`: `LLM_BASE_URL` env var (`src/config.py:18`)

### 6.3 Dashboard UI

**Tech stack (confirmed):**
- **Framework:** Next.js 16.1.6 with App Router (`dashboard/src/app/` directory)
- **Language:** TypeScript (strict mode)
- **Styling:** Tailwind CSS v4
- **Icons:** lucide-react v0.563.0
- **Database:** @supabase/supabase-js v2.94.1 (direct client-side queries)
- **Tables:** @tanstack/react-table v8.21.3 (for complex table UIs)
- **State:** React hooks only (useState, useEffect) - no Redux/Zustand
- **API Routes:** `dashboard/src/app/api/[route]/route.ts` (NextRequest/NextResponse)

**New route:** `dashboard/src/app/sources/page.tsx`

**Navigation:** Add entry to `dashboard/src/components/nav.tsx` (line 7-15 `navItems` array). Use `Settings2` or `Sliders` icon from lucide-react.

**Component patterns (matching existing codebase):**
- `'use client'` directive for interactive pages
- White cards with borders: `bg-white rounded-lg border p-4`
- Form inputs: `focus:ring-2 focus:ring-blue-500`
- Primary buttons: `bg-blue-600 text-white`
- Status messages: error in `red-50`, success in `green-50`
- Loading states: `Loader2` spinner from lucide-react
- Active nav state: `bg-blue-100 text-blue-700`

**Reference pages:**
- `/settings` (`dashboard/src/app/settings/page.tsx`) — most similar CRUD pattern
- `/errors` (`dashboard/src/app/errors/page.tsx`) — read-only data display

**Layout:**

```
Source Parameter Management
---

[Source selector / tabs: All | Greenhouse | Lever | Ashby | ... ]

+-------------------------------------------------------+
| Greenhouse                              [Enabled Y]    |
|-------------------------------------------------------|
| Board Slugs (156 companies)              [Edit] [+Add] |
| +---------------------------------------------------+ |
| | anthropic, stripe, notion, figma, ...  [Show All]  | |
| +---------------------------------------------------+ |
|                                                        |
| Last fetched: 2026-02-06 00:51 UTC                     |
| Last run: 155 succeeded, 1 failed (embed)              |
+-------------------------------------------------------+

+-------------------------------------------------------+
| Indeed                                  [Enabled N]    |
|-------------------------------------------------------|
| Last error: scrape_indeed_all_queries() got an         |
|    unexpected keyword argument 'browser_type'          |
|                                                        |
| Search Queries                           [Edit]        |
|   "strategy operations austin tx"                      |
|   "chief of staff austin tx"                           |
|                                                        |
| Location: austin_tx                      [Edit]        |
| Browser Type: chromium                   [Edit]        |
|                                                        |
| Last fetched: 2026-02-06 00:53 UTC (0 jobs)            |
+-------------------------------------------------------+

+-------------------------------------------------------+
| Global Filters                                         |
|-------------------------------------------------------|
| Location Include Patterns                [Edit]        |
|   austin, remote, anywhere, ...                        |
|                                                        |
| Title Exclude Patterns (removes 2,321 jobs) [Edit]     |
|   intern, junior, senior director, ...                 |
|                                                        |
| Title Include - Primary (203 matches)    [Edit]        |
|   chief of staff, strategy, operations, ...            |
|                                                        |
| Title Include - Desperate (129 matches)  [Edit]        |
|   project manager, program manager, ...                |
|                                                        |
| Last filter run: 18,572 -> 332 jobs                    |
+-------------------------------------------------------+
```

**Functional Requirements:**

1. **Read all parameters** from `source_parameters` table, grouped by source
2. **Inline editing** for simple values (strings, numbers, booleans)
3. **Modal/expanded editor** for array values (board slugs, search queries, filter patterns) with add/remove/reorder
4. **Enable/disable toggle** per source (writes `enabled` parameter)
5. **Last run stats** pulled from `pipeline_runs.source_stats` JSONB column (read-only, not editable)
6. **Last error display** pulled from `pipeline_errors` table (read-only)
7. **Validation** before save (e.g., non-empty arrays, valid regex for filter patterns)
8. **Audit trail** via `updated_at` and `updated_by` columns

**API routes to create:**
- `GET /api/sources` — Read all source_parameters, grouped by source
- `PUT /api/sources` — Update a parameter value (body: `{id, parameter_value}`)
- `GET /api/sources/stats` — Read latest run stats from `pipeline_runs.source_stats`
- `GET /api/sources/errors` — Read recent errors per source from `pipeline_errors`

**Non-functional Requirements:**
- Changes take effect on the next pipeline run (no hot-reload needed)
- Dashboard should load in < 2 seconds
- Mobile-responsive is nice-to-have, not required

### 6.4 Pipeline Integration

The pipeline must be updated to read parameters from the database instead of (or in addition to) hardcoded configs.

**Migration strategy:**
1. Create `source_parameters` table
2. Write a seed migration that reads current hardcoded values and inserts them
3. Update each source's fetch function to read from `source_parameters` first, fall back to hardcoded defaults if not found
4. Once confirmed working, remove hardcoded values and make database the source of truth

**Functions to modify during refactor:**

| Source | Current Config Location | Function to Update |
|--------|------------------------|-------------------|
| BuiltIn | Hardcoded in `builtin.py:22-27` | `builtin.fetch_jobs()` — read `max_pages`, `base_url` from DB |
| Indeed | Hardcoded in `indeed.py:35-44` + `main.py:36-37,274-278` | `main.py` call site + `indeed.scrape_indeed_all_queries()` params |
| Wellfound | Hardcoded in `wellfound.py:52-63` | New authenticated scraper reads from DB |
| YC | Env vars in `config.py:39-42` + hardcoded in `yc_companies.py:35-45` | `yc_companies.run_yc_discovery()` |
| Global Filters | Hardcoded in `filters.py:15-116` | `filters.py` module-level constants |
| Scoring | Hardcoded in `scoring.py:16` + `client.py:20` | `scoring.py` BATCH_SIZE, `client.py` LLM_TIMEOUT |

**Backward compatibility:** During migration, the pipeline should log whether it's reading from database or falling back to hardcoded values, so you can verify the cutover.

---

## 7. Implementation Notes for Claude Code

### 7.1 Discovery Phase

**COMPLETED.** The codebase audit has been performed. See Appendix A for full findings.

Key findings:
- Source parameters are split: ATS sources (Greenhouse/Lever/Ashby/Workday) read board tokens from the `companies` table; non-ATS sources (BuiltIn/Indeed/Wellfound/YC) use hardcoded constants and env vars
- The raw job schema maps to two tables: `raw_jobs` (audit trail) and `jobs` (canonical, deduplicated)
- Pipeline processing is a clean 6-phase flow in `src/main.py:62` with importable functions
- Dashboard uses Next.js 16.1.6 App Router + TypeScript + Tailwind CSS v4
- The existing Wellfound scraper (`src/discovery/wellfound.py`) has 652 lines of reusable parsing logic

### 7.2 Implementation Order

1. `source_parameters` table + seed migration
2. Wellfound scraper: cookie validation + refresh flow
3. Wellfound scraper: GraphQL extraction + parsing (reuse existing `__NEXT_DATA__` parsing)
4. Wellfound scraper: pipeline integration (normalize, ingest, trigger processing)
5. Dashboard: source parameter management page
6. Pipeline: refactor sources to read from `source_parameters` table
7. Testing + documentation

### 7.3 File Structure (Actual Project Layout)

```
src/
  config.py                          # Env vars, feature flags (modify: add source_parameters reader)
  main.py                            # Pipeline orchestrator (modify: Phase 5 refactor)
  discovery/
    wellfound.py                     # Existing broken scraper (reuse parsing logic)
    wellfound_graphql.py             # NEW: Authenticated GraphQL scraper module
    greenhouse.py                    # Existing (modify in Phase 5)
    lever.py                         # Existing (modify in Phase 5)
    ashby.py                         # Existing (modify in Phase 5)
    workday.py                       # Existing (modify in Phase 5)
    builtin.py                       # Existing (modify in Phase 5)
    indeed.py                        # Existing (modify in Phase 5)
    yc_companies.py                  # Existing (modify in Phase 5)
  processing/
    deduplication.py                 # Existing (no changes needed)
    filters.py                       # Existing (modify in Phase 5: read patterns from DB)
    scoring.py                       # Existing (modify in Phase 5: read batch_size from DB)
  storage/
    supabase_client.py               # Existing (no changes needed; already has all required methods)
  llm/
    client.py                        # Existing (modify in Phase 5: read timeout/model from DB)
  utils/
    source_parameters.py             # NEW: Database-backed parameter reader with fallback

scripts/
  schema.sql                         # Existing schema (reference only)
  migration_source_parameters.sql    # NEW: Create source_parameters table
  seed_source_parameters.py          # NEW: Seed existing hardcoded params into DB
  wellfound_scraper.py               # NEW: CLI entry point for authenticated Wellfound scraper

dashboard/
  src/
    app/
      sources/
        page.tsx                     # NEW: Source parameter management page
      api/
        sources/
          route.ts                   # NEW: CRUD API for source_parameters
          stats/
            route.ts                 # NEW: Read pipeline run stats per source
          errors/
            route.ts                 # NEW: Read recent errors per source
    components/
      nav.tsx                        # MODIFY: Add /sources nav item
      source-card.tsx                # NEW: Reusable source parameter card component
      array-editor-modal.tsx         # NEW: Modal for editing array values
```

---

## 8. Success Criteria

1. Running `python scripts/wellfound_scraper.py` with valid cookies returns Wellfound jobs and they appear in the pipeline's scored results
2. Cookie expiration is detected automatically and refresh instructions are clear enough to complete in < 90 seconds
3. All source parameters are visible on the dashboard management page
4. Editing a parameter on the dashboard changes pipeline behavior on the next run
5. No regression to existing sources (Greenhouse, Lever, Ashby, Workday, BuiltIn)

---

## 9. Open Questions (Updated with Audit Findings)

1. **Wellfound GraphQL schema:** Exact query structure, required headers, and pagination model need to be captured from browser DevTools. **This is a manual prerequisite for Phase 2 — Andrew must capture a HAR file while browsing Wellfound job search pages.** See Appendix B for capture instructions.

2. **Cookie lifetime:** How long do Wellfound session cookies last before expiring? Determines how often the refresh flow is triggered. To be observed empirically.

3. ~~**Dashboard tech stack:** What framework is the existing dashboard built with?~~
   **RESOLVED:** Next.js 16.1.6, App Router, TypeScript, Tailwind CSS v4, lucide-react, @supabase/supabase-js, @tanstack/react-table. See Section 6.3.

4. **Rate limits:** Does Wellfound rate-limit authenticated GraphQL requests? If so, what are the thresholds? To be tested carefully. The existing scraper uses 3.0s delay between requests (`src/discovery/wellfound.py:62`) — start with the same.

5. ~~**Existing parameter storage:** Where exactly are current source parameters defined?~~
   **RESOLVED:** See Section 6.2 for complete mapping with file paths and line numbers.

---

## Appendix A: Codebase Audit Findings

### Source Parameter Storage Summary

| Source | Storage Type | Config Location | Feature Flag |
|--------|-------------|-----------------|-------------|
| Greenhouse | Database (`companies` table) | `src/main.py:139` | None (always on) |
| Lever | Database (`companies` table) | `src/main.py:140` | None (always on) |
| Ashby | Database (`companies` table) | `src/main.py:141` | None (always on) |
| Workday | Database (`companies` table) | `src/main.py:142` | `WORKDAY_ENABLED` (`src/config.py:36`) |
| BuiltIn | Hardcoded constants | `src/discovery/builtin.py:22-27` | `BUILTIN_ENABLED` (`src/config.py:32`) |
| Indeed | Hardcoded + main.py args | `src/discovery/indeed.py:35-44`, `src/main.py:274-278` | `ENABLE_INDEED` (`src/main.py:36`) |
| Wellfound | Hardcoded constants | `src/discovery/wellfound.py:52-63` | `WELLFOUND_ENABLED` (`src/config.py:29`) |
| YC | Env vars + hardcoded | `src/config.py:39-42`, `src/discovery/yc_companies.py:35-45` | `YC_DISCOVERY_ENABLED` (`src/config.py:39`) |
| Global Filters | Hardcoded constants | `src/processing/filters.py:15-116` | None |
| Scoring | Hardcoded + env vars | `src/processing/scoring.py:16`, `src/llm/client.py:20` | None |

### Deduplication Source Authority Hierarchy

From `src/processing/deduplication.py:14-25`:

| Source | Authority Score |
|--------|----------------|
| `greenhouse_api`, `lever_api`, `ashby_api`, `workday_api` | 100 (direct ATS) |
| `builtin`, `wellfound` | 50 (niche boards) |
| `indeed` | 30 (aggregator) |

### Existing Wellfound Scraper Analysis

**File:** `src/discovery/wellfound.py` (652 lines)

**Reusable components:**
- `_extract_from_next_data()` (lines 170-215): Finds `<script id="__NEXT_DATA__">`, parses JSON, navigates Apollo state
- `_parse_apollo_state()` (lines 218-265): Processes flat Apollo cache, indexes by `__typename`, builds company lookup
- `_transform_apollo_job()` (lines 268-387): Transforms job data to pipeline schema, resolves company refs, extracts salary/equity
- `_transform_job_listing()` (lines 390-480): Alternative transform for direct job listing format
- Output schema (lines 366-387): Already matches pipeline's expected dict format
- `WellfoundBlockedError` exception class (lines 103-113)
- Deduplication by `apply_url` (lines 99-101)

**Must be replaced:**
- HTTP GET approach (lines 135-167 `_fetch_search_page`): Blocked by DataDome
- Browser-like header spoofing (lines 33-49): Insufficient for DataDome bypass
- Public session with `requests.Session()`: Replace with authenticated cookie-based session

**Integration point:** Called from `src/main.py:302-314` via `run_wellfound_discovery(run_id)` wrapped in `safe_fetch()`.

### Pipeline Run Stats Storage

The `pipeline_runs` table has a `source_stats` JSONB column (not in `scripts/schema.sql` but added via migration). It stores per-source analytics:

```json
{
  "greenhouse_api": {"raw_found": 1234, "companies_queried": 156, "companies_with_jobs": 98, "errors": 2},
  "lever_api": {"raw_found": 456, ...},
  "builtin": {"raw_found": 89, ...},
  "wellfound": {"raw_found": 0, "errors": 1},
  "scoring": {"total_scored": 24, "high": 3, "medium": 7, "low": 8, "exclude": 6},
  "filters": {"total_before_filters": 1789, "passed_location": 450, "passed_title_exclusion": 200, "passed_title_inclusion": 43}
}
```

This is the data source for the "Last run stats" display on the source management dashboard.

---

## Appendix B: HAR Capture Instructions for Andrew

Before Phase 2 (Wellfound scraper) can begin, Andrew needs to capture the actual GraphQL requests that Wellfound's frontend makes during a job search. This is a manual prerequisite.

### Steps

1. **Open Chrome DevTools** (F12) on any tab
2. **Navigate to** `https://wellfound.com/role/l/strategy-operations/austin`
3. **Log in** to your Wellfound account if prompted
4. **In DevTools Network tab:**
   - Filter by "Fetch/XHR"
   - Clear the log (trash can icon)
5. **Scroll down** on the job search page to trigger pagination / lazy loading
6. **Click** into 2-3 job listings to capture those requests too
7. **Look for requests to** `/graphql` or any XHR that returns job data
8. **For each GraphQL request, record:**
   - The full request URL
   - Request method (POST)
   - Request headers (especially `Cookie`, `X-CSRF-Token`, `Content-Type`)
   - Request body (the GraphQL query + variables)
   - Response body (the shape of the data)

### Alternative: HAR Export

1. Complete steps 1-6 above
2. Right-click in the Network tab -> "Save all as HAR with content"
3. Save as `wellfound-capture.har`
4. Place in project root (gitignored)

### What We Need From the Capture

- **Required cookie names** (which cookies are actually sent)
- **GraphQL query name and structure** (operation name, query text, variables)
- **Pagination mechanism** (cursor? page number? offset?)
- **Response schema** (what fields are returned per job)
- **CSRF token header** (name and where to obtain it)

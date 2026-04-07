# Agent 1: Pipeline Backend — source_parameters + Pipeline Refactor

You are one of 3 agents building concurrently on `master`. Read `docs/specs/agent-coordination-wellfound-source-mgmt.md` for the full coordination plan and shared contracts.

You own the Python backend: create the `source_parameters` infrastructure (Phase 1), then refactor the pipeline to read config from the database (Phase 5).

---

## Your File Ownership (STRICT)

You may ONLY create or modify these files. Do not touch anything else.

**Create:**
- `scripts/migration_source_parameters.sql`
- `scripts/seed_source_parameters.py`
- `src/utils/source_parameters.py`
- `tests/unit/test_source_parameters.py`

**Modify:**
- `.gitignore` (append only)
- `src/discovery/builtin.py`
- `src/main.py`
- `src/discovery/yc_companies.py`
- `src/config.py`
- `src/discovery/workday.py`
- `src/processing/filters.py`
- `src/processing/scoring.py`
- `src/llm/client.py`

**DO NOT touch** any file under `dashboard/`, any `wellfound_cookies.py`, `wellfound_graphql.py`, or `scripts/wellfound_scraper.py`.

---

## Phase 1: source_parameters Table + Seed

### 1.1: SQL Migration File

Create `scripts/migration_source_parameters.sql` with this exact schema (other agents code against it):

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

### 1.2: Seed Script (Must Also Create Table)

Create `scripts/seed_source_parameters.py`. This script must:

1. **Create the table if it doesn't exist.** Use the Supabase client to attempt a query. If the table doesn't exist (you'll get a PostgREST error like `relation "source_parameters" does not exist`), create it. Try multiple approaches:
   - First: attempt `supabase.table('source_parameters').select('id').limit(1).execute()` — if it works, table exists
   - If it fails: try using `supabase.postgrest.rpc()` or `supabase.rpc()` to execute the DDL
   - If RPC doesn't work: try using `psycopg2` (install it: `pip install psycopg2-binary`) with a Postgres connection string derived from `SUPABASE_URL` and a `DATABASE_URL` env var
   - Last resort: read `scripts/migration_source_parameters.sql` and print it with clear instructions
   - **The goal is: by the time the seed script finishes, the table exists and is populated. Use whatever approach works.**

2. **Seed all parameters.** Read the actual hardcoded values from the codebase files listed below. Use upsert (on conflict `source, parameter_key`) so the script is idempotent.

3. **Print a summary:** `Seeded N parameters across M sources`

Read the following files to extract the actual current values:

| Source | Parameter Key | Where to Read Value | Description |
|--------|--------------|-------------------|-------------|
| `greenhouse` | `enabled` | Hardcode `true` (no flag exists) | Enable Greenhouse |
| `lever` | `enabled` | Hardcode `true` | Enable Lever |
| `ashby` | `enabled` | Hardcode `true` | Enable Ashby |
| `workday` | `enabled` | `src/config.py` line 36: `WORKDAY_ENABLED` default | Enable Workday |
| `workday` | `timeout` | `src/discovery/workday.py` line 21: `WORKDAY_TIMEOUT = 15` | Request timeout (seconds) |
| `workday` | `page_size` | `src/discovery/workday.py` line ~68: `'limit': 20` | Jobs per API request |
| `builtin` | `enabled` | `src/config.py` line 32: `BUILTIN_ENABLED` default | Enable BuiltIn |
| `builtin` | `company_discovery_enabled` | `src/config.py` line 33 | Auto-discover companies |
| `builtin` | `max_pages` | `src/main.py` line 234: called with `max_pages=5` | Max pages to scrape |
| `builtin` | `request_delay` | `src/discovery/builtin.py` line 25: `REQUEST_DELAY = 1.5` | Delay between requests (sec) |
| `builtin` | `request_timeout` | `src/discovery/builtin.py` line 26 | Request timeout (sec) |
| `builtin` | `base_url` | `src/discovery/builtin.py` line 22 | Base URL |
| `indeed` | `enabled` | `src/main.py` line 36: `ENABLE_INDEED = True` | Enable Indeed |
| `indeed` | `search_queries` | `src/discovery/indeed.py` lines 35-44: `DEFAULT_QUERIES` list | 8 query strings |
| `indeed` | `location` | `src/main.py` line 275: `"Austin, TX"` | Search location |
| `indeed` | `max_pages_per_query` | `src/main.py` line 37: `INDEED_MAX_PAGES_PER_QUERY = 2` | Pages per query |
| `indeed` | `browser_type` | `src/main.py` line 278: `"firefox"` | Playwright browser |
| `indeed` | `headless` | `src/main.py` line 277: `True` | Run headless |
| `indeed` | `fromage` | `src/discovery/indeed.py` line ~73: `14` | Jobs from last N days |
| `wellfound` | `enabled` | Hardcode `false` (broken, pending new scraper) | Enable Wellfound |
| `wellfound` | `search_paths` | `src/discovery/wellfound.py` lines 52-59: `SEARCH_PATHS` list | 6 URL paths |
| `wellfound` | `request_delay` | `src/discovery/wellfound.py` line 62: `3.0` | Delay (sec) |
| `wellfound` | `request_timeout` | `src/discovery/wellfound.py` line 63: `15` | Timeout (sec) |
| `yc` | `enabled` | `src/config.py` line 39 | Enable YC discovery |
| `yc` | `staleness_days` | `src/config.py` line 40: default `7` | Skip if ran within N days |
| `yc` | `location_keywords` | `src/discovery/yc_companies.py` line ~35 | Location keywords list |
| `yc` | `industry_keywords` | `src/discovery/yc_companies.py` lines ~36-39 | Industry keywords list |
| `yc` | `request_delay` | `src/discovery/yc_companies.py` line ~45: `1.5` | Delay (sec) |
| `global_filters` | `local_patterns` | `src/processing/filters.py` line 15 | `['austin', 'texas']` |
| `global_filters` | `remote_patterns` | `src/processing/filters.py` line 18 | `['remote', 'anywhere']` |
| `global_filters` | `non_us_indicators` | `src/processing/filters.py` lines 21-30 | Full 35-item list |
| `global_filters` | `title_exclude_substrings` | `src/processing/filters.py` lines 35-74 | Full 74-item list |
| `global_filters` | `title_include_primary` | `src/processing/filters.py` lines 83-89 | Full 18-item list |
| `global_filters` | `title_include_desperate` | `src/processing/filters.py` lines 95-116 | Full 16-item list |
| `scoring` | `batch_size` | `src/processing/scoring.py` line 16: `20` | Jobs per LLM batch |
| `scoring` | `llm_timeout` | `src/llm/client.py` line 20: `60` | LLM API timeout (sec) |

**Important:** Read the actual files to get the actual values. Do not hardcode approximations.

### 1.3: Reader Module

Create `src/utils/source_parameters.py`:

```python
def get_param(source: str, key: str, default=None):
    """
    Read a parameter from source_parameters table.

    - Caches all params for a source on first access (5 min TTL)
    - Returns `default` if not found or on any DB error (never crashes)
    - Logs warning when falling back to default
    """

def clear_cache():
    """Clear the in-memory parameter cache."""
```

Requirements:
- On first call for a `source`, fetch ALL rows for that source in one query, cache in a module-level dict
- Cache TTL: 5 minutes via `time.time()`
- On ANY exception (connection error, table missing, etc.), catch it, log warning, return `default`
- The pipeline must NEVER crash because of this module

### 1.4: Gitignore

Append to `.gitignore`:
```
# Wellfound scraper
.wellfound-cookies.json
*.har
```

### 1.5: Unit Tests

Create `tests/unit/test_source_parameters.py`:
- Test `get_param()` returns default when DB is unavailable (mock Supabase client to raise)
- Test caching: second call for same source doesn't re-query
- Test `clear_cache()` forces re-fetch
- Test TTL expiry triggers re-fetch
- Mock `supabase` client for all tests — do not make real DB calls

### Phase 1 Commit

After all Phase 1 files are created, run the seed script:
```bash
python scripts/seed_source_parameters.py
```

If it succeeds, commit:
```
feat: Add source_parameters table, seed script, and reader module
```

Stage only your files:
```bash
git add scripts/migration_source_parameters.sql scripts/seed_source_parameters.py src/utils/source_parameters.py tests/unit/test_source_parameters.py .gitignore
```

---

## Phase 5: Pipeline Refactor to Database-Backed Config

Now refactor each source module to read config from `get_param()` instead of hardcoded constants.

### Refactor Pattern

```python
from src.utils.source_parameters import get_param

# BEFORE
MAX_PAGES = 10

# AFTER
MAX_PAGES = get_param('builtin', 'max_pages', default=10)
```

**Keep the old value as the `default` parameter.** This is the safety net.

### 5.1: BuiltIn (`src/discovery/builtin.py`)

At the top of the file, add:
```python
from src.utils.source_parameters import get_param
```

Replace constants (lines 22-27):
- `BASE_URL` -> `get_param('builtin', 'base_url', default='https://www.builtinaustin.com')`
- `REQUEST_DELAY` -> `get_param('builtin', 'request_delay', default=1.5)`
- `REQUEST_TIMEOUT` -> `get_param('builtin', 'request_timeout', default=15)`
- `MAX_PAGES` -> `get_param('builtin', 'max_pages', default=10)`

Also update the call in `src/main.py` line 234: replace hardcoded `max_pages=5` with:
```python
max_pages=get_param('builtin', 'max_pages', default=5)
```

### 5.2: Indeed (`src/main.py`)

Replace in `src/main.py`:
- Line 36: `ENABLE_INDEED = True` -> `ENABLE_INDEED = get_param('indeed', 'enabled', default=True)`
- Line 37: `INDEED_MAX_PAGES_PER_QUERY = 2` -> `INDEED_MAX_PAGES_PER_QUERY = get_param('indeed', 'max_pages_per_query', default=2)`
- Lines 274-278: Replace hardcoded call args with `get_param()` reads for `location`, `browser_type`, `headless`

### 5.3: YC Discovery

In `src/discovery/yc_companies.py`, replace:
- `LOCATION_KEYWORDS` -> `get_param('yc', 'location_keywords', default=[existing list])`
- `INDUSTRY_KEYWORDS` -> `get_param('yc', 'industry_keywords', default=[existing list])`
- `REQUEST_DELAY_SECONDS` -> `get_param('yc', 'request_delay', default=1.5)`

In `src/config.py`:
- `YC_STALENESS_DAYS` default -> `get_param('yc', 'staleness_days', default=7)`

### 5.4: Workday (`src/discovery/workday.py`)

Replace line 21:
- `WORKDAY_TIMEOUT = 15` -> `WORKDAY_TIMEOUT = get_param('workday', 'timeout', default=15)`

### 5.5: Global Filters (`src/processing/filters.py`)

Replace module-level lists (lines 15-116):
- `LOCAL_PATTERNS` -> `get_param('global_filters', 'local_patterns', default=['austin', 'texas'])`
- `REMOTE_PATTERNS` -> `get_param('global_filters', 'remote_patterns', default=['remote', 'anywhere'])`
- `NON_US_INDICATORS` -> `get_param('global_filters', 'non_us_indicators', default=[...keep full list...])`
- `EXCLUDE_TITLE_SUBSTRINGS` -> `get_param('global_filters', 'title_exclude_substrings', default=[...keep full list...])`
- `INCLUDE_TITLE_SUBSTRINGS` -> `get_param('global_filters', 'title_include_primary', default=[...keep full list...])`
- `DESPERATE_TITLE_SUBSTRINGS` -> `get_param('global_filters', 'title_include_desperate', default=[...keep full list...])`

### 5.6: Scoring (`src/processing/scoring.py`)

Replace line 16:
- `BATCH_SIZE = 20` -> `BATCH_SIZE = get_param('scoring', 'batch_size', default=20)`

### 5.7: LLM Client (`src/llm/client.py`)

Replace line 20:
- `LLM_TIMEOUT = 60` -> `LLM_TIMEOUT = get_param('scoring', 'llm_timeout', default=60)`

### 5.8: Enable/Disable Checks (`src/main.py`)

Add `from src.utils.source_parameters import get_param` to imports (line ~23).

Update each source's `if` check to read from DB with env var as fallback default:
- Workday (line 208): `if get_param('workday', 'enabled', default=WORKDAY_ENABLED):`
- BuiltIn (line 230): `if get_param('builtin', 'enabled', default=BUILTIN_ENABLED):`
- Indeed (line 270): `if get_param('indeed', 'enabled', default=ENABLE_INDEED):`
- YC (line 296): `if get_param('yc', 'enabled', default=YC_DISCOVERY_ENABLED):`
- Wellfound (line 303): `if get_param('wellfound', 'enabled', default=WELLFOUND_ENABLED):`

### Phase 5 Verification

Run all tests:
```bash
py -m pytest tests/unit/ -v
```

All existing tests must still pass. Also verify imports work:
```bash
python -c "from src.utils.source_parameters import get_param; print('OK')"
python -c "from src.main import run_pipeline; print('OK')"
```

### Phase 5 Commit

Stage only your modified files:
```bash
git add src/discovery/builtin.py src/main.py src/discovery/yc_companies.py src/config.py src/discovery/workday.py src/processing/filters.py src/processing/scoring.py src/llm/client.py
```

Commit:
```
feat: Refactor pipeline sources to read config from source_parameters table
```

Do NOT push.

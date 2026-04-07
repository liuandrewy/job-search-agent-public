# Agent 3: Wellfound Scraper — Authenticated Cookie-Based Scraper + Pipeline Integration

You are one of 3 agents building concurrently on `master`. Read `docs/specs/agent-coordination-wellfound-source-mgmt.md` for the full coordination plan and shared contracts.

You own the Wellfound scraper: build the authenticated cookie-based scraper (Phase 2) and wire it into the pipeline (Phase 3).

---

## Your File Ownership (STRICT)

You may ONLY create or modify these files. Do not touch anything else.

**Create:**
- `src/discovery/wellfound_cookies.py`
- `src/discovery/wellfound_graphql.py`
- `scripts/wellfound_scraper.py`
- `tests/unit/test_wellfound_graphql.py`

**DO NOT touch** any file under `dashboard/`, any `src/main.py`, any `src/config.py`, `scripts/seed_source_parameters.py`, `src/utils/source_parameters.py`, or any other file not listed above.

---

## Context: Read These Files First

Before writing any code, read these files to understand the project's existing patterns:

1. `src/discovery/wellfound.py` — The existing (broken) Wellfound scraper. **Critical:** It contains fully working `__NEXT_DATA__` parsing and Apollo state extraction. You will import and reuse these functions directly.
2. `src/storage/supabase_client.py` — Database client. Study `save_raw_jobs()`, `upsert_job()`, `create_pipeline_run()`, `complete_pipeline_run()`, `log_pipeline_error()`, `link_run_raw_to_canonical()`.
3. `src/processing/deduplication.py` — `deduplicate_jobs()` function.
4. `src/processing/filters.py` — `apply_hard_filters_with_stats()` function.
5. `src/processing/scoring.py` — `score_unscored_jobs_in_db()` function.
6. `src/main.py` — Pipeline orchestrator. Study how it calls each source, builds stats, and completes runs.
7. `src/utils/logging_config.py` — Logging pattern used across the project.

---

## Approach: `__NEXT_DATA__` with Authenticated Session

**Do NOT attempt to reverse-engineer Wellfound's GraphQL API.** We don't have a HAR capture, and we don't need one.

The existing scraper at `src/discovery/wellfound.py` already has fully working code to:
- Fetch search pages via HTTP GET
- Extract `__NEXT_DATA__` from the HTML
- Parse Apollo state cache to extract job listings
- Transform jobs to the pipeline's standard schema

The only reason it's broken is that unauthenticated requests get 403'd by DataDome. **Your job is to make the same HTTP requests but with authenticated session cookies.** That's it.

**Strategy:**
1. Load cookies from `.wellfound-cookies.json`
2. Attach them to a `requests.Session`
3. Fetch the same search URLs the existing scraper uses
4. Pass the HTML to the existing `_extract_from_next_data()` and `_parse_apollo_state()` functions
5. Feed results through the pipeline

---

## Phase 2: Scraper Core

### Task 2.1: Cookie Storage Module

Create `src/discovery/wellfound_cookies.py`.

```python
"""Cookie management for authenticated Wellfound scraping."""

import json
import os
from pathlib import Path
from typing import Optional, Dict

COOKIE_FILE = '.wellfound-cookies.json'
```

**Functions to implement:**

#### `load_cookies() -> Optional[Dict[str, str]]`
- Look for cookie file at project root (`.wellfound-cookies.json`)
- Also check env var `WELLFOUND_COOKIES_JSON` (for Railway deployment — the env var contains the raw JSON string)
- Return dict of `{cookie_name: cookie_value}` or `None` if not found
- Log where cookies were loaded from

#### `save_cookies(cookies: Dict[str, str]) -> None`
- Write to `.wellfound-cookies.json` at project root
- Pretty-print JSON for readability

#### `validate_cookies(cookies: Dict[str, str]) -> bool`
- Make a lightweight GET request to `https://wellfound.com/role/l/strategy-operations/austin` with the cookies attached
- If response status is 200 and contains `__NEXT_DATA__`, return `True`
- If 403 or redirect to login page, return `False`
- Use a 15-second timeout
- Catch all exceptions and return `False`

#### `interactive_cookie_refresh() -> Optional[Dict[str, str]]`
- Print numbered instructions for the user:
  ```
  Wellfound cookies expired. Refresh required (~60 seconds).

  1. Open Chrome and navigate to: https://wellfound.com/role/l/strategy-operations/austin
  2. Log in if prompted
  3. Open DevTools (F12) -> Application tab -> Cookies -> wellfound.com
  4. Copy ALL cookie name=value pairs (or export as JSON)
  5. Paste the JSON below (or type 'skip' to abort):
  ```
- Accept JSON input from stdin
- Parse and validate the pasted cookies
- If valid, save and return them
- If invalid, print error and return `None`

#### `generate_chrome_prompt() -> str`
- Return a pre-written prompt string that instructs Claude for Chrome to:
  1. Navigate to `https://wellfound.com/role/l/strategy-operations/austin`
  2. Wait for page load
  3. Extract all cookies for `wellfound.com` domain
  4. Format as JSON: `{"cookie_name": "cookie_value", ...}`
  5. Print the JSON
- The prompt should be self-contained and copy-pasteable

### Task 2.2: GraphQL/Extraction Module

Create `src/discovery/wellfound_graphql.py`.

**Important:** This module does NOT use GraphQL directly. It fetches HTML pages with authenticated cookies and reuses the existing `__NEXT_DATA__` parser. The name is kept for consistency with the coordination plan.

```python
"""Authenticated Wellfound job discovery via __NEXT_DATA__ extraction.

Uses session cookies to bypass DataDome anti-bot protection,
then reuses the existing __NEXT_DATA__ / Apollo state parser
from src/discovery/wellfound.py.
"""

import time
import traceback
from typing import List, Dict, Optional

import requests

from src.discovery.wellfound import (
    _extract_from_next_data,
    _parse_apollo_state,
    _transform_apollo_job,
    _transform_job_listing,
    _extract_from_html,
    REQUEST_HEADERS,
    SEARCH_PATHS,
    REQUEST_DELAY,
    REQUEST_TIMEOUT,
    WellfoundBlockedError,
)
from src.discovery.wellfound_cookies import load_cookies, validate_cookies
from src.utils.logging_config import get_logger

logger = get_logger(__name__)
```

**Functions to implement:**

#### `fetch_wellfound_authenticated(cookies: Dict[str, str], search_paths: Optional[List[str]] = None, request_delay: Optional[float] = None) -> List[Dict]`

This is the main entry point. It replaces `run_wellfound_discovery()` from the old scraper.

- Create a `requests.Session()` with `REQUEST_HEADERS`
- Add cookies to the session: `session.cookies.update(cookies)`
- Iterate over `search_paths` (default: `SEARCH_PATHS` from wellfound.py)
- For each path:
  - Build URL: `f'https://wellfound.com{path}'`
  - GET with timeout `REQUEST_TIMEOUT`
  - If 403: log warning, try one retry after 5s delay, if still 403 break (cookies likely expired)
  - If 200: call `_extract_from_next_data(response.text)`
  - If `_extract_from_next_data` returns None: try `_extract_from_html(response.text)`
  - Deduplicate by `apply_url` within results
  - Sleep `request_delay` (default: `REQUEST_DELAY`) between requests
- Return combined list of all jobs

#### `fetch_single_page(session: requests.Session, url: str) -> List[Dict]`

Helper for fetching a single search page.

- GET the URL
- Handle 403 (raise `WellfoundBlockedError`), 404 (return []), other errors (raise)
- Call `_extract_from_next_data(response.text)` first
- Fall back to `_extract_from_html(response.text)`
- Return list of job dicts

#### `normalize_for_raw_jobs(jobs: List[Dict], run_id: str) -> List[Dict]`

Transform the output of `_extract_from_next_data` / `_transform_apollo_job` to match the `raw_jobs` table schema exactly.

The existing transform functions return dicts with keys like `source`, `title`, `apply_url`, `description_snippet`, `company_name`, `location`, `posted_at`, `is_remote`, `raw_payload`, etc.

The `raw_jobs` table expects (from `scripts/schema.sql`):
```python
{
    'source': 'wellfound',
    'title': job['title'],
    'apply_url': job['apply_url'],
    'snippet': job.get('description_snippet', ''),
    'company_token': 'wellfound',
    'external_id': str(job.get('raw_payload', {}).get('id', '')),
    'raw_data': job.get('raw_payload', {}),
    'department': job.get('department', ''),
    'posted_at': job.get('posted_at'),
    'employment_type': job.get('employment_type', ''),
    'is_remote': job.get('is_remote', False),
}
```

Map each job accordingly. The `run_id` is not part of the dict — `save_raw_jobs()` adds it automatically.

### Task 2.3: CLI Entry Point

Create `scripts/wellfound_scraper.py`.

```python
#!/usr/bin/env python
"""Wellfound authenticated job scraper.

Usage:
    python scripts/wellfound_scraper.py                    # Full run
    python scripts/wellfound_scraper.py --dry-run          # Fetch and display, don't save
    python scripts/wellfound_scraper.py --validate-cookies  # Check cookie validity
    python scripts/wellfound_scraper.py --generate-chrome-prompt  # Print Claude for Chrome prompt
    python scripts/wellfound_scraper.py --ingest-only      # Save raw jobs, skip filtering/scoring
"""

import argparse
import json
import sys
import os

# Add project root to path so imports work
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
```

**argparse flags:**
- `--dry-run`: Fetch jobs, print summary, don't write to DB
- `--validate-cookies`: Just check if cookies are valid, exit 0 (valid) or 1 (invalid)
- `--generate-chrome-prompt`: Print the Claude for Chrome prompt and exit
- `--ingest-only`: Save raw jobs to DB but skip filtering and scoring
- `--refresh-cookies`: Force interactive cookie refresh before running

**Main flow (`def main()`):**

```python
def main():
    args = parse_args()

    # --generate-chrome-prompt: print and exit
    if args.generate_chrome_prompt:
        from src.discovery.wellfound_cookies import generate_chrome_prompt
        print(generate_chrome_prompt())
        return

    # Load cookies
    from src.discovery.wellfound_cookies import (
        load_cookies, validate_cookies, interactive_cookie_refresh, save_cookies
    )

    cookies = load_cookies()

    # --refresh-cookies: force refresh
    if args.refresh_cookies or cookies is None:
        if cookies is None:
            print("No cookies found.")
        cookies = interactive_cookie_refresh()
        if cookies is None:
            print("Cookie refresh failed. Exiting.")
            sys.exit(1)
        save_cookies(cookies)

    # Validate cookies
    print("Validating cookies...")
    if not validate_cookies(cookies):
        print("Cookies are expired or invalid.")
        if args.validate_cookies:
            sys.exit(1)
        # Try interactive refresh
        cookies = interactive_cookie_refresh()
        if cookies is None or not validate_cookies(cookies):
            print("Cookie refresh failed. Exiting.")
            sys.exit(1)
        save_cookies(cookies)

    print("Cookies are valid.")
    if args.validate_cookies:
        return

    # Fetch jobs
    from src.discovery.wellfound_graphql import fetch_wellfound_authenticated

    # Try to read search paths from source_parameters (Agent 1's module)
    search_paths = None
    request_delay = None
    try:
        from src.utils.source_parameters import get_param
        search_paths = get_param('wellfound', 'search_paths', default=None)
        request_delay = get_param('wellfound', 'request_delay', default=None)
    except ImportError:
        pass  # Agent 1's module not available yet — use defaults

    print("Fetching Wellfound jobs...")
    jobs = fetch_wellfound_authenticated(
        cookies,
        search_paths=search_paths,
        request_delay=request_delay,
    )

    print(f"Found {len(jobs)} jobs")

    if not jobs:
        print("No jobs found. This might indicate an auth issue or empty search results.")
        return

    # --dry-run: print and exit
    if args.dry_run:
        for job in jobs:
            print(f"  {job.get('title', '?')} @ {job.get('company_name', '?')} — {job.get('apply_url', '?')}")
        print(f"\nTotal: {len(jobs)} jobs (dry run — nothing saved)")
        return

    # === Pipeline integration (Phase 3) ===
    # ... see Phase 3 tasks below
```

For Phase 2, implement everything up to and including `--dry-run`. The pipeline integration section (after `--dry-run`) is Phase 3.

### Task 2.4: Unit Tests

Create `tests/unit/test_wellfound_graphql.py`.

Write tests using `unittest.mock` — do NOT make real HTTP requests or DB calls.

**Test cases:**

1. **`test_normalize_for_raw_jobs`** — Pass a job dict (in the format returned by `_transform_apollo_job`) and verify the output matches `raw_jobs` schema with correct field mapping.

2. **`test_fetch_handles_403_gracefully`** — Mock `requests.Session.get` to return 403. Verify `fetch_wellfound_authenticated` logs a warning and returns empty list (doesn't crash).

3. **`test_fetch_handles_empty_next_data`** — Mock response with HTML that has `__NEXT_DATA__` but no job data. Verify returns empty list.

4. **`test_fetch_deduplicates_by_url`** — Mock two search paths returning overlapping jobs (same `apply_url`). Verify duplicates are removed.

5. **`test_cookie_load_from_file`** — Mock `pathlib.Path.exists` and `open` to return a JSON cookie file. Verify `load_cookies()` returns the parsed dict.

6. **`test_cookie_load_from_env`** — Set `WELLFOUND_COOKIES_JSON` env var (via `monkeypatch` or `mock.patch.dict`). Verify `load_cookies()` reads from env.

7. **`test_cookie_load_returns_none_when_missing`** — No file and no env var. Verify returns `None`.

8. **`test_validate_cookies_returns_true_on_200`** — Mock `requests.get` to return 200 with `__NEXT_DATA__` in body. Verify returns `True`.

9. **`test_validate_cookies_returns_false_on_403`** — Mock `requests.get` to return 403. Verify returns `False`.

10. **`test_generate_chrome_prompt_returns_string`** — Verify `generate_chrome_prompt()` returns a non-empty string containing `wellfound.com`.

Use this fixture for job data in normalization tests:
```python
SAMPLE_APOLLO_JOB = {
    'source': 'wellfound',
    'source_identifier': 'wellfound',
    'title': 'Strategy & Operations Manager',
    'company_name': 'TechStartup Inc',
    'location': 'Austin, TX',
    'apply_url': 'https://wellfound.com/company/techstartup/jobs/12345',
    'description_html': '',
    'description_snippet': 'Join our team to drive strategic initiatives...',
    'department': '',
    'posted_at': '2026-02-01T00:00:00Z',
    'salary_min': 120000,
    'salary_max': 160000,
    'salary_currency': 'USD',
    'salary_text': '$120K - $160K',
    'is_remote': False,
    'raw_payload': {
        'id': '12345',
        'title': 'Strategy & Operations Manager',
        '_wellfound_equity': '0.5% - 1.0%',
        '_wellfound_company_stage': 'Series A',
    }
}
```

---

## Phase 3: Pipeline Integration

Now wire the scraper into the full pipeline flow. All changes go in `scripts/wellfound_scraper.py` — after the `--dry-run` check.

### Task 3.1-3.7: Full Pipeline Flow

Add this to the `main()` function, after the `--dry-run` block:

```python
    # === Pipeline integration ===
    from src.storage.supabase_client import SupabaseClient
    from src.discovery.wellfound_graphql import normalize_for_raw_jobs
    from src.processing.deduplication import deduplicate_jobs
    from src.processing.filters import apply_hard_filters_with_stats
    from src.processing.scoring import score_unscored_jobs_in_db

    db = SupabaseClient()

    # 1. Create pipeline run
    run_id = db.create_pipeline_run()
    print(f"Pipeline run: {run_id}")

    try:
        # 2. Normalize for raw_jobs schema and save
        raw_jobs = normalize_for_raw_jobs(jobs, run_id)
        saved_count = db.save_raw_jobs(run_id, raw_jobs)
        print(f"Saved {saved_count} raw jobs")

        if args.ingest_only:
            # Complete run with basic stats
            stats = {'wellfound_raw': len(raw_jobs), 'wellfound_saved': saved_count}
            source_stats = {'wellfound': {'jobs_found': len(jobs), 'raw_saved': saved_count}}
            db.complete_pipeline_run(run_id, stats, source_stats)
            print(f"Ingest-only complete. Run: {run_id}")
            return

        # 3. Deduplication
        deduped = deduplicate_jobs(jobs)
        print(f"After dedup: {len(deduped)} jobs")

        # 4. Hard filters (location + title two-pass)
        filter_result = apply_hard_filters_with_stats(deduped)
        filtered_jobs = filter_result['passed']
        print(f"After filters: {len(filtered_jobs)} jobs passed")

        # 5. Upsert canonical jobs
        upserted = 0
        for job in filtered_jobs:
            try:
                db.upsert_job(job)
                upserted += 1
            except Exception as e:
                print(f"  Error upserting {job.get('title', '?')}: {e}")
        print(f"Upserted {upserted} canonical jobs")

        # 6. Link raw to canonical
        try:
            db.link_run_raw_to_canonical(run_id)
        except Exception as e:
            print(f"Warning: link_run_raw_to_canonical failed: {e}")

        # 7. Score (unless ingest-only, already handled above)
        scoring_stats = {}
        try:
            scoring_stats = score_unscored_jobs_in_db(run_id)
            print(f"Scoring complete: {scoring_stats}")
        except Exception as e:
            print(f"Warning: scoring failed: {e}")
            try:
                db.log_pipeline_error(
                    run_id, 'wellfound', 'scoring',
                    'scoring_error', str(e)[:500],
                    None
                )
            except Exception:
                pass

        # 8. Complete run with stats
        stats = {
            'wellfound_raw': len(raw_jobs),
            'wellfound_deduped': len(deduped),
            'wellfound_filtered': len(filtered_jobs),
            'wellfound_upserted': upserted,
        }
        source_stats = {
            'wellfound': {
                'jobs_found': len(jobs),
                'raw_saved': saved_count,
                'after_dedup': len(deduped),
                'after_filter': len(filtered_jobs),
                'upserted': upserted,
            }
        }
        if scoring_stats:
            stats.update(scoring_stats if isinstance(scoring_stats, dict) else {})

        db.complete_pipeline_run(run_id, stats, source_stats)
        print(f"\nWellfound scrape complete!")
        print(f"  Run ID: {run_id}")
        print(f"  Raw: {len(raw_jobs)} | Deduped: {len(deduped)} | Filtered: {len(filtered_jobs)} | Upserted: {upserted}")

    except Exception as e:
        print(f"Pipeline error: {e}")
        try:
            db.log_pipeline_error(
                run_id, 'wellfound', 'pipeline',
                'pipeline_error', str(e)[:500],
                None
            )
            db.fail_pipeline_run(run_id, str(e))
        except Exception:
            pass
        sys.exit(1)
```

### Task 3.8: Error Logging

Throughout the scraper, log errors to `pipeline_errors` via `db.log_pipeline_error()`. The signature is:
```python
db.log_pipeline_error(run_id, source, identifier, error_type, message, stack_trace)
```

Where:
- `source` = `'wellfound'`
- `identifier` = the URL or step that failed (truncated to 200 chars)
- `error_type` = one of: `'blocked'`, `'fetch_error'`, `'parse_error'`, `'scoring_error'`, `'pipeline_error'`
- `message` = error message (truncated to 500 chars)
- `stack_trace` = traceback string or `None`

---

## Phase 3 Verification

Run unit tests:
```bash
py -m pytest tests/unit/test_wellfound_graphql.py -v
```

All tests must pass. Also verify imports work:
```bash
python -c "from src.discovery.wellfound_cookies import load_cookies; print('OK')"
python -c "from src.discovery.wellfound_graphql import fetch_wellfound_authenticated; print('OK')"
python -c "from scripts.wellfound_scraper import main; print('OK')"
```

---

## Commit

Stage only your files:
```bash
git add src/discovery/wellfound_cookies.py src/discovery/wellfound_graphql.py scripts/wellfound_scraper.py tests/unit/test_wellfound_graphql.py
```

Commit:
```
feat: Add authenticated Wellfound scraper with cookie management and pipeline integration
```

Do NOT push.

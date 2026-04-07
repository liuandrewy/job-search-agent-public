# Ashby Discovery via Common Crawl — Validation-First Approach

## Context

**Problem:** The pipeline only discovers Ashby jobs from companies already in the database. Standard Fleet (`jobs.ashbyhq.com/standardfleet`) — a great-fit "Head of Business Operations" role — was invisible because there's no mechanism to discover new Ashby companies. Common Crawl index mining yields **3,144 Ashby slugs** vs the handful we currently track.

**Approach:** Build the Common Crawl discovery + Posting API as a **standalone script** that runs independently of the existing pipeline. Compare its output against what we already have. Don't touch `src/discovery/ashby.py` or the pipeline.

## Validated Facts (from live testing)

- **Common Crawl:** `CC-MAIN-2026-12` index yields ~2,459 slugs from a single index. Union across indexes = 3,144.
- **Posting API:** `GET https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true` — returns full JSON with descriptions, compensation, addresses.
- **Hit rate:** 73% of CC slugs return 200 with jobs. 27% are 404 or empty.
- **Rate limits:** Zero rate limiting observed at 20 rapid requests. Avg response time 547ms.
- **Standard Fleet:** Confirmed discoverable — 5 jobs returned, target job ID found.
- **Posting API response fields per job:** `id`, `title`, `department`, `team`, `employmentType`, `location`, `isRemote`, `workplaceType`, `publishedAt`, `jobUrl`, `applyUrl`, `descriptionHtml`, `descriptionPlain`, `compensation` (structured with min/max/currency/interval), `address.postalAddress` (region/country/locality), `secondaryLocations`, `isListed`.

## Implementation Spec

### New file: `scripts/discover_ashby_boards.py`

Standalone CLI script. No changes to existing pipeline code.

#### CLI interface
```
python scripts/discover_ashby_boards.py [--skip-crawl] [--skip-validate] [--limit N] [--output PATH]
```
- `--skip-crawl`: Skip Common Crawl fetch, use cached slugs from `_ashby_slugs_from_cc.json`
- `--skip-validate`: Skip posting API validation, use cached validation results
- `--limit N`: Only validate first N slugs (for testing)
- `--output PATH`: Output report path (default: `reports/ashby_discovery_{date}.json`)

#### Step 1: Slug Discovery from Common Crawl

```python
def discover_slugs_from_commoncrawl() -> set[str]:
```

1. Query Common Crawl CDX API for `jobs.ashbyhq.com/*` URLs:
   ```
   GET https://index.commoncrawl.org/CC-MAIN-2026-12-index?url=jobs.ashbyhq.com/*&output=json&fl=url&limit=20000
   ```
   Try indexes in order: `CC-MAIN-2026-13`, `CC-MAIN-2026-12`, `CC-MAIN-2026-09` (use first that works).

2. Parse JSON lines response. Each line is `{"url": "https://jobs.ashbyhq.com/SLUG/..."}`.

3. Extract slug = first path segment after domain. Filter out:
   - `api`, `_next`, `static`, `favicon.ico`, `robots.txt`
   - Slugs containing `.` or `%` (URL-encoded garbage)
   - Slugs shorter than 2 chars

4. Merge with `_ashby_slugs_from_cc.json` if it exists (union).

5. Save updated slug list back to `_ashby_slugs_from_cc.json`.

6. Return set of unique slugs.

#### Step 2: Validate Slugs Against Posting API

```python
def validate_slugs(slugs: set[str]) -> dict[str, dict]:
```

1. For each slug, call:
   ```
   GET https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true
   ```

2. Classify response:
   - HTTP 200 + `len(jobs) > 0` → `"active"` — store job count and list of job titles
   - HTTP 200 + `len(jobs) == 0` → `"dormant"`
   - HTTP 404 → `"dead"`
   - HTTP 429 → exponential backoff (2s, 4s, 8s), retry up to 3 times

3. Rate limiting: 0.3s delay between requests. Use `ThreadPoolExecutor(max_workers=5)` for parallelism (effective ~15 req/s with response time factored in — back off if 429s appear).

4. Progress logging every 100 slugs.

5. Cache results to `_ashby_validation_cache.json` so reruns don't re-validate known slugs. Cache entry expires after 7 days.

6. Return dict of `{slug: {"status": "active", "job_count": 5, "titles": [...], "company_name": "..."}}`.

**Extracting company name:** The posting API response doesn't include org name at the top level. To get it, make one call to the GraphQL API:
```
POST https://jobs.ashbyhq.com/api/non-user-graphql
{"operationName": "ApiOrganizationFromHostedJobsPageName", "variables": {"organizationHostedJobsPageName": slug}}
```
This returns `{"data": {"organization": {"name": "Standard Fleet"}}}`. Only call this for active+relevant boards (not all 3,000).

#### Step 3: Relevance Scan

```python
def scan_relevance(validated: dict[str, dict]) -> dict[str, dict]:
```

1. Load title filter keywords from the project's filter system. Import from `src/processing/filters.py` or load `source_parameters` directly from Supabase:
   - `title_include_primary`: strategy, operations, bizops, chief of staff, etc.
   - `title_exclude_substrings`: engineer, sales, recruiter, etc.

2. For each active board, check if any job title:
   - Contains at least one include keyword AND
   - Does NOT contain any exclude keyword

3. Tag board as `relevant: true/false`. Store matching titles.

#### Step 4: Comparison Against Current Database

```python
def compare_with_database() -> dict:
```

1. Call `get_active_companies()` from `src/storage/supabase_client.py` (or query Supabase directly).
2. Filter to `ats_provider == 'ashby'`, extract set of `ats_token` values.
3. Compare:
   - **`already_tracked`**: slugs in both CC results AND our database
   - **`tracked_not_in_cc`**: slugs in our DB but NOT in CC (coverage gap)
   - **`new_from_cc`**: slugs in CC but NOT in our DB
   - **`new_and_relevant`**: subset of new slugs where relevance scan found matching titles

#### Step 5: Generate Report

Output JSON to `reports/ashby_discovery_{date}.json`:
```json
{
  "run_date": "2026-03-23",
  "slugs_discovered": 3144,
  "validation": {
    "active": 2100,
    "dormant": 400,
    "dead": 644
  },
  "relevance": {
    "relevant_boards": 350,
    "irrelevant_boards": 1750
  },
  "comparison": {
    "already_tracked": 85,
    "tracked_not_in_cc": 12,
    "new_from_cc": 3059,
    "new_and_relevant": 265
  },
  "top_new_companies": [
    {
      "slug": "standardfleet",
      "name": "Standard Fleet",
      "job_count": 5,
      "relevant_titles": ["Head of Business Operations"],
      "location": "San Francisco Bay Area"
    }
  ]
}
```

Also print a human-readable summary to stdout.

## What NOT To Change

- `src/discovery/ashby.py` — existing pipeline code, untouched
- `src/main.py` — pipeline orchestration, untouched
- `companies` table schema — no new columns yet
- Any other pipeline or dashboard code

## Dependencies

- `requests` (already in project)
- `dotenv` (already in project)
- Standard library: `json`, `argparse`, `datetime`, `time`, `concurrent.futures`, `pathlib`

## How to Run

```bash
# Full run (fetch CC + validate + compare)
python scripts/discover_ashby_boards.py

# Quick test (use cached slugs, validate 50)
python scripts/discover_ashby_boards.py --skip-crawl --limit 50

# Skip validation, just compare cached results
python scripts/discover_ashby_boards.py --skip-crawl --skip-validate
```

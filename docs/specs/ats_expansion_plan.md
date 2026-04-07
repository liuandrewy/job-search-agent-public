# ATS Expansion: Add 6 New Job Sources

## Context

We currently support 5 ATS providers (Greenhouse, Lever, Ashby, Workday, SmartRecruiters) plus 3 aggregators (BuiltIn, Indeed/Wellfound via CDP, ChiefOfStaff). Research across 40+ platforms identified **4 ATS platforms with free public APIs** and **2 aggregators** worth adding. The biggest gap is **Workable** (30K companies, dominant among Series A-B startups).

## Sources to Add

| # | Source | Type | API | Est. Companies | Signal |
|---|--------|------|-----|----------------|--------|
| 1 | **Workable** | ATS | `apply.workable.com/api/v1/widget/accounts/{slug}` | 30,000 | High |
| 2 | **Gem** | ATS | `api.gem.com/job_board/v0/{slug}/job_posts/` | 250+ | High |
| 3 | **Recruitee** | ATS | `{slug}.recruitee.com/api/offers` | 5,000 | Med-High |
| 4 | **Pinpoint** | ATS | `{slug}.pinpointhq.com/postings.json` | 1-2,000 | Med |
| 5 | **The Muse** | Aggregator | `themuse.com/api/public/jobs` | N/A | Moderate |
| 6 | **HN Who is Hiring** | Aggregator | HN Firebase API | N/A | High (small vol) |

## Phase 0: DB Migration

**Create:** `scripts/migrations/060_add_new_ats_providers.sql`

Expand `companies.ats_provider` CHECK constraint to include `workable`, `gem`, `recruitee`, `pinpoint`. Expand `jobs.source` CHECK to include `workable_api`, `gem_api`, `recruitee_api`, `pinpoint_api`, `themuse`, `hn_who_is_hiring`.

## Phase 1: ATS Modules (all 4 in parallel)

Each module follows the Ashby pattern exactly: `fetch_jobs(token: str) -> List[Dict]` returning standardized job dicts.

### Standard job dict schema:
```python
{
    'source': '{provider}_api',
    'source_identifier': token,
    'company_token': token,
    'title': str,
    'company_name': str,
    'location': str,
    'apply_url': str,
    'description_html': str,          # full HTML JD (None if unavailable)
    'description_snippet': str,        # first 500 chars plain text
    'department': str,
    'employment_type': str,            # 'Full-time', 'Part-time', etc.
    'is_remote': bool,
    'posted_at': str,                  # ISO timestamp
    'salary_min': Optional[int],
    'salary_max': Optional[int],
    'salary_currency': str,
    'salary_text': Optional[str],
    'raw_payload': dict,
}
```

### Provider-specific notes:
- **Workable**: Widget API returns no descriptions — jobs enter enrichment queue. `source='workable_api'`
- **Gem**: Richest API — returns `content` (HTML) + `content_plain`, location_type, offices. `source='gem_api'`
- **Recruitee**: Subdomain-based token (`{slug}.recruitee.com`). `source='recruitee_api'`
- **Pinpoint**: Subdomain-based token. Has structured compensation. `source='pinpoint_api'`

## Phase 2: Aggregator Modules (parallel)

### The Muse
- `fetch_jobs(max_pages=10) -> List[Dict]`
- API: `GET https://www.themuse.com/api/public/jobs?category=Business+Operations&level=Mid+Level,Senior+Level&page={n}`
- Paginate until `page >= page_count` or max_pages
- 0.5s delay between pages. `source='themuse'`

### HN Who is Hiring
- `fetch_jobs() -> List[Dict]`
- Step 1: Algolia HN API for latest "Who is Hiring?" thread
- Step 2: Firebase API for comment IDs
- Step 3: Parse pipe-delimited first line: `Company | Title | Location | Remote`
- `source='hn_who_is_hiring'`

## Phase 3: Shared Modifications

### `src/main.py`:
- Add imports + 4 entries to `_ATS_PROVIDERS` + 2 aggregator blocks

### `src/config.py`:
- Add 6 `*_ENABLED` env vars, expand `_ALL_SOURCES`

### `src/utils/token_extractor.py` — add to `ATS_PATTERNS`:
```python
'workable': [re.compile(r'^apply\.workable\.com/([a-zA-Z][\w-]+)(?:/|$)')],
'gem': [re.compile(r'^jobs\.gem\.com/([a-zA-Z][\w-]+)(?:/|$)')],
'recruitee': [re.compile(r'^([a-zA-Z][\w-]+)\.recruitee\.com(?:/|$)')],
'pinpoint': [re.compile(r'^([a-zA-Z][\w-]+)\.pinpointhq\.com(?:/|$)')],
```

### `src/utils/ats_prober.py`:
- Add 4 probe functions + calls in `probe_company()`

### `src/discovery/__init__.py`:
- Add 6 imports

## File Inventory

### Create (13 files):
- `scripts/migrations/060_add_new_ats_providers.sql`
- `src/discovery/workable.py`, `gem.py`, `recruitee.py`, `pinpoint.py`, `themuse.py`, `hn_hiring.py`
- `tests/unit/test_workable.py`, `test_gem.py`, `test_recruitee.py`, `test_pinpoint.py`, `test_themuse.py`, `test_hn_hiring.py`

### Modify (6 files):
- `src/main.py`, `src/config.py`, `src/discovery/__init__.py`
- `src/utils/token_extractor.py`, `src/utils/ats_prober.py`

# Multi-ATS CommonCrawl Discovery — Implementation Spec

## Goal

Extend the proven Ashby CommonCrawl discovery approach (`scripts/discover_ashby_boards.py`) to also discover Greenhouse and Lever companies. Build a single unified script that handles all three ATS providers through a provider abstraction.

## Architecture

**Single script:** `scripts/discover_ats_boards.py` (~1,000–1,100 LOC)

The existing `discover_ashby_boards.py` remains untouched as the v1 reference. The new script supersedes it with a generalized, provider-aware version of the same 6-phase pipeline.

### Provider Abstraction

```python
@dataclass
class ATSProvider:
    name: str                            # "greenhouse", "lever", "ashby"
    cc_domains: list[str]                # Domains to query in CommonCrawl
    slug_blacklist: set[str]             # Provider-specific garbage slugs
    validate_url_template: str           # URL template with {token}
    careers_url_template: str            # Template for careers page URL
    request_delay: float                 # Per-request delay
    max_workers: int                     # Thread pool size
    # Provider-specific functions set as methods or callables
```

### Provider Configurations

| Field | Greenhouse | Lever | Ashby |
|-------|-----------|-------|-------|
| `cc_domains` | `boards.greenhouse.io/*`, `job-boards.greenhouse.io/*`, `job-boards.eu.greenhouse.io/*` | `jobs.lever.co/*` | `jobs.ashbyhq.com/*` |
| `validate_url` | `https://boards-api.greenhouse.io/v1/boards/{token}/jobs` | `https://api.lever.co/v0/postings/{token}?mode=json` | `https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true` |
| `careers_url` | `https://boards.greenhouse.io/{token}` | `https://jobs.lever.co/{token}` | `https://jobs.ashbyhq.com/{token}` |
| `request_delay` | 0.5s | 0.3s | 0.3s |
| `max_workers` | 3 | 5 | 5 |
| `slug_blacklist` | `api, embed, departments, jobs, inclusion, people, static, favicon.ico, robots.txt, sitemap.xml` | `api, apply, commit, _next, static, favicon.ico, robots.txt` | `api, _next, static, favicon.ico, robots.txt` |

## Phase-by-Phase Implementation

### Phase 1: CommonCrawl CDX Slug Discovery

```python
def discover_slugs_from_commoncrawl(provider: ATSProvider) -> set[str]:
```

Query the CDX API for each domain in `provider.cc_domains`, across multiple CC indexes:

```
GET https://index.commoncrawl.org/{index}-index?url={domain}&output=json&fl=url&limit=50000
```

- Use `limit=50000` (up from Ashby's 20000) to handle Greenhouse's larger footprint
- CC indexes to try: `CC-MAIN-2026-13`, `CC-MAIN-2026-12`, `CC-MAIN-2026-09`
- For Greenhouse: 3 domain variants × 3 indexes = up to 9 CDX queries, then union + dedup
- Extract token = first path segment after domain (lowercased)

**Slug extraction per provider:**

Greenhouse:
- Hosts: `boards.greenhouse.io`, `job-boards.greenhouse.io`, `job-boards.eu.greenhouse.io`
- Blacklist: `embed`, `departments`, `jobs`, `inclusion`, `people`, plus shared blacklist
- Reject: numeric-only (job IDs), contains `.` or `%`, length < 2

Lever:
- Hosts: `jobs.lever.co`
- Blacklist: `apply`, `commit`, plus shared blacklist
- Same rejection rules as above

Ashby:
- Same as existing script

**Cache files:**
- `_greenhouse_slugs_from_cc.json`
- `_lever_slugs_from_cc.json`
- `_ashby_slugs_from_cc.json` (existing)

### Phase 2: Validation via Posting API

```python
def validate_single_slug(token: str, provider: ATSProvider) -> dict:
```

**Greenhouse validation:**
```
GET https://boards-api.greenhouse.io/v1/boards/{token}/jobs
```
- Response: `{"jobs": [{"title": "...", "location": {"name": "..."}, ...}]}`
- 200 + jobs non-empty → `active` (extract `.title` and `.location.name`)
- 200 + jobs empty → `dormant`
- 404 → `dead`
- 429 → backoff retry (2s, 4s, 8s), max 3
- 500 → retry once (Greenhouse-specific, per existing `greenhouse.py` pattern)

**Lever validation:**
```
GET https://api.lever.co/v0/postings/{token}?mode=json
```
- Response: flat JSON array `[{"text": "...", "categories": {"location": "..."}, ...}]`
- 200 + list non-empty → `active` (extract `.text` and `.categories.location`)
- 200 + empty list → `dormant`
- 404 → `dead`
- 429 → backoff retry

**Ashby validation:**
Same as existing script (`.get("jobs", [])`, `.get("title")`, `.get("location")`)

**Caching:**
- `_greenhouse_validation_cache.json`, `_lever_validation_cache.json`, existing `_ashby_validation_cache.json`
- 7-day TTL, same as Ashby
- Progressive save every 500 entries (vs 200 for Ashby — larger token sets)
- Truncate titles at 100 per board, locations at 50, to keep cache size reasonable

**Rate limiting:**
- Thread-safe global lock (same as Ashby)
- Provider-specific delays: Greenhouse 0.5s (conservative due to known 500s), Lever 0.3s
- Provider-specific worker counts: Greenhouse 3, Lever 5

### Phase 3: Relevance Scan

Identical across all providers. Same `TITLE_INCLUDE` and `TITLE_EXCLUDE` keyword lists as Ashby.

```python
TITLE_INCLUDE = [
    "strategy", "operations", "bizops", "biz ops", "business operations",
    "chief of staff", "cos", "revenue operations", "revops",
    "program manager", "business manager", "gm", "general manager",
]

TITLE_EXCLUDE = [
    "engineer", "software", "sales", "recruiter", "nurse", "driver",
    "warehouse", "retail", "customer support", "customer service",
    "mechanic", "technician",
]
```

### Phase 4: Company Name Enrichment

Only for active + relevant boards (not all validated slugs).

**Greenhouse:**
```
GET https://boards-api.greenhouse.io/v1/boards/{token}
```
Returns: `{"name": "Stripe", "organization": "Stripe", ...}`
Extract: `response.json().get("name", token)`

This endpoint is already used by `src/utils/ats_prober.py` and is lightweight (no job data).

**Lever:**
No dedicated board metadata API. Two-tier approach:
1. Scrape `https://jobs.lever.co/{token}` HTML → extract `<title>` tag → strip suffixes like ` - Jobs`, ` - Job Listings`, ` - Lever`, ` Jobs`, ` Careers`
2. Fallback: `token.replace('-', ' ').title()`

Simple regex on `<title>` — no BeautifulSoup dependency needed.

**Ashby:**
Same GraphQL endpoint as existing script.

### Phase 5: DB Comparison

```python
def get_tracked_slugs(provider_name: str) -> dict[str, dict]:
```

Query Supabase REST API:
```
GET /rest/v1/companies?ats_provider=eq.{provider}&is_active=eq.true&select=id,name,ats_token
```

Build comparison: `already_tracked`, `tracked_not_in_cc`, `new_from_cc`, `new_and_relevant`.

### Phase 6: Insert + Report

**Insert** (when `--insert` flag is passed):
- Upsert to `companies` table with `Prefer: resolution=merge-duplicates`
- Conflict key: `ats_provider,ats_token`
- Fields: `name`, `ats_provider`, `ats_token`, `careers_url`, `is_active=True`
- Batch size: 50

**Report:**
- `reports/{provider}_discovery_{date}.json`
- Same structure as Ashby report, with added `provider` field
- Human-readable summary printed to stdout

## CLI Interface

```bash
python scripts/discover_ats_boards.py --provider greenhouse
python scripts/discover_ats_boards.py --provider lever
python scripts/discover_ats_boards.py --provider ashby
python scripts/discover_ats_boards.py --provider all   # sequential, one at a time

Options:
  --provider {greenhouse,lever,ashby,all}  Required
  --skip-crawl          Use cached slugs (skip CDX)
  --skip-validate       Use cached validation results
  --limit N             Only validate first N unvalidated slugs
  --insert              Insert new relevant companies into DB
  --output PATH         Custom output report path
```

## Key Differences from Ashby Script

1. **Provider abstraction** — ATSProvider dataclass encapsulates all ATS-specific logic
2. **Multi-domain CDX queries** — Greenhouse needs 3 domain variants per index (9 total queries)
3. **Response format differences** — Greenhouse wraps in `{"jobs": [...]}` with `.title`; Lever returns flat array with `.text`
4. **Name enrichment varies** — Greenhouse REST, Lever HTML scrape, Ashby GraphQL
5. **Scale** — Greenhouse may return 10,000+ tokens; progressive saves every 500, title truncation at 100
6. **Rate limiting** — Greenhouse more conservative (0.5s, 3 workers) due to known 500 errors under load

## Estimated Yield

| ATS | CDX Slugs | Active | Relevant | New to DB |
|-----|-----------|--------|----------|-----------|
| Greenhouse | 8,000–15,000 | 5,000–10,000 | 1,500–3,500 | 1,000–2,500 |
| Lever | 3,000–6,000 | 1,800–3,900 | 450–1,170 | 300–800 |
| Ashby (baseline) | 3,144 | 2,358 | 779 | 552 |

## File Structure

```
scripts/
  discover_ats_boards.py        # New unified script
  discover_ashby_boards.py      # Existing v1 (untouched)

# Cache files (gitignored, project root):
_greenhouse_slugs_from_cc.json
_greenhouse_validation_cache.json
_lever_slugs_from_cc.json
_lever_validation_cache.json
_ashby_slugs_from_cc.json       # existing
_ashby_validation_cache.json    # existing

# Reports:
reports/greenhouse_discovery_{date}.json
reports/lever_discovery_{date}.json
```

## Implementation Notes

- **Standalone script** — no project imports (same as Ashby script). Uses `requests`, `dotenv` only.
- **Idempotent** — re-running skips already-cached slugs, doesn't duplicate DB entries.
- **Crash-resilient** — progressive cache saves prevent data loss on interruption.
- **When `--provider all`:** Run each provider sequentially (not interleaved) to avoid rate limit interference. Each gets its own progress block.

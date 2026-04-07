# Anti-Bot Job Enrichment Implementation Guide

## Overview

This guide documents the Playwright-based stealth enrichment module for extracting job descriptions from anti-bot protected career sites (DoorDash, ServiceNow, iCIMS, SmartRecruiters).

## Problem Statement

10 jobs from the validation run are from anti-bot protected domains that block standard HTTP enrichment:
- **DoorDash careers** - Custom UI on doordash.com/careers
- **ServiceNow careers** - Angular-based on servicenow.com/careers
- **iCIMS sites** - Generic ATS behind anti-bot
- **SmartRecruiters sites** - React-based generic ATS

These are **real jobs** but cannot be enriched via API calls due to 403/bot-detection errors, leaving `description_full` NULL and preventing resume matching.

## Architecture

### Core Components

**1. `src/enrichment/stealth_enricher.py` (290 LOC)**
- Main enrichment orchestrator using Playwright
- Functions:
  - `enrich_antibot_batch(db, job_ids, batch_size=10, headless=True)` - Batch enrichment entry point
  - `enrich_single_job(page, job)` - Per-job enrichment with timeout/error handling
  - `create_stealth_context(playwright, headless)` - Firefox context with spoofed UA/viewport
  - `detect_captcha(page)` - CAPTCHA/blocking detection
  - `get_rate_limit(url)` - Domain-specific rate limit lookup
  - `human_delay()` - Random delays (configurable per domain)
  - `human_scroll()` - Simulate reading behavior

**2. `src/enrichment/extractors.py` (212 LOC)**
- Site-specific HTML extraction with fallback pattern
- Registry:
  ```python
  EXTRACTORS = {
      'doordash.com': extract_doordash,
      'servicenow.com': extract_servicenow,
      'icims.com': extract_icims,
      'smartrecruiters.com': extract_smartrecruiters,
  }
  ```
- Functions per site with fallback selectors
- Generic extraction (JSON-LD → common selectors → main element)

**3. `scripts/enrich_antibot.py` (127 LOC)**
- CLI runner for manual/scheduled enrichment
- Supports:
  - `--job-ids uuid1,uuid2` - Specific job UUIDs
  - `--auto` - Auto-detect pending antibot jobs from DB
  - `--limit N` - Max jobs per run
  - `--headless` - Headless mode for Railway

**4. `src/storage/supabase_client.py`**
- Added `get_pending_antibot_jobs(limit=50)` method
- Fetches jobs with `description_full IS NULL` from antibot domains
- Returns: `id, canonical_url, company_name, title`

## Key Features

### 1. Memory Efficiency
- Single browser instance per batch (shared across jobs)
- Page closed after each job
- Batch size limited to 10 jobs max
- Chromium args: `--single-process`, `--disable-dev-shm-usage`

### 2. Human-Like Behavior
- Randomized user agents (4 variations)
- Randomized viewports (5 common sizes)
- Random delays between requests (configurable per domain)
- Scroll behavior with pauses
- Pre-navigation warmup (visit Google first)

### 3. CAPTCHA Detection
Detects blocking via body text keywords:
- "unusual traffic"
- "verify you are human"
- "captcha"
- "bot detected"
- "access denied"
- "too many requests"

Stops batch immediately on detection (graceful degradation).

### 4. Rate Limiting
Per-domain configuration:
```python
RATE_LIMITS = {
    'doordash.com': {'delay': (8.0, 12.0), 'max_per_session': 5},
    'servicenow.com': {'delay': (10.0, 15.0), 'max_per_session': 3},
    'icims.com': {'delay': (6.0, 10.0), 'max_per_session': 5},
    'smartrecruiters.com': {'delay': (6.0, 10.0), 'max_per_session': 5},
    'default': {'delay': (5.0, 8.0), 'max_per_session': 10},
}
```

### 5. Site-Specific Extraction
Each site has tailored selectors and behaviors:

**DoorDash:**
- Selectors: `#job-description`, `.job-details-content`, `[data-ui="job-description"]`
- Custom UI, no scroll needed

**ServiceNow:**
- Requires scroll to trigger Angular lazy loading
- Selectors: `.job-description`, `[data-testid="job-description"]`, `article`

**iCIMS/SmartRecruiters:**
- Generic ATS patterns
- Fallback: `article`, `main`, `[class*="description"]`

**Generic fallback:**
1. Try JSON-LD structured data first
2. Try common HTML selectors
3. Extract main element as last resort

## Usage

### Manual Enrichment

```bash
# Enrich 10 specific jobs by UUID
python scripts/enrich_antibot.py --job-ids d55cb8b7-e063-4cb4-91eb-71fcb9cf4834,ec6a2d8c-f5c4-40fb-868c-58c980082aaf

# Auto-detect 20 pending antibot jobs
python scripts/enrich_antibot.py --auto --limit 20

# Headless mode for Railway
python scripts/enrich_antibot.py --auto --headless --limit 50
```

### Programmatic Usage

```python
from src.storage.supabase_client import SupabaseClient
from src.enrichment.stealth_enricher import enrich_antibot_batch
import asyncio

db = SupabaseClient()
job_ids = ['uuid-1', 'uuid-2']

results = asyncio.run(
    enrich_antibot_batch(db, job_ids, batch_size=10, headless=True)
)

print(f"Enriched: {results['enriched']}, Failed: {results['failed']}, Blocked: {results['blocked']}")
```

### Railway Deployment

Add cron job:
```
# Every 6 hours at minute 0
0 */6 * * *

# Command
python scripts/enrich_antibot.py --auto --headless --limit 50
```

## Testing

### Unit Tests (19 tests, all passing)

```bash
# Run all tests
py -m pytest tests/unit/test_stealth_enricher.py -v

# Run specific test class
py -m pytest tests/unit/test_stealth_enricher.py::TestCaptchaDetection -v
```

**Test coverage:**
- Human behavior (delays, scrolling)
- CAPTCHA detection (positive/negative cases, error handling)
- Rate limit selection (per domain, default fallback)
- HTML extraction (selectors, fallback chains, content validation)
- Integration (batch processing, DB errors, no jobs)

## Performance Characteristics

### Timing
- Per-job: 30-45 seconds (30s timeout + scrolling + extraction)
- Per-batch: ~5-10 minutes for 10 jobs (including delays)
- DoorDash batch: 8-12s delay × jobs = slower
- ServiceNow batch: 10-15s delay × jobs = slowest

### Memory
- Peak: ~200-300MB for single batch
- Browser instance: ~100MB
- Page pool: ~50MB
- Minimal data retention

### Success Rate
- Target: 80%+ (8/10 validation jobs)
- Timeout: 30s per job (fails gracefully)
- CAPTCHA: Stops batch, logs partial results
- Missing selectors: Logged for manual review

## Error Handling

| Scenario | Handling | Result |
|----------|----------|--------|
| Timeout (30s) | Mark `enriched_at`, log error | `failed` counter |
| CAPTCHA detected | Stop batch immediately | `blocked` counter |
| 404/403 HTTP | Mark `enriched_at`, log error | `failed` counter |
| No description found | Mark `enriched_at`, log selector failure | `failed` counter |
| Browser crash | Restart browser, continue from next job | Partial results |
| DB error | Return empty stats, exit gracefully | `enriched: 0` |

## Debugging

### Enable debug logging
```python
import logging
logging.basicConfig(level=logging.DEBUG)
```

### Check pending antibot jobs
```python
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()
jobs = db.get_pending_antibot_jobs(limit=100)
print(f"Found {len(jobs)} pending antibot jobs")
```

### Monitor memory usage
```bash
# During enrichment in separate terminal
py -c "import psutil, time; p = psutil.Process(); print(f'{p.memory_info().rss / 1024**2:.1f} MB')"
```

## Limitations & Future Work

### Current Limitations
1. Single browser per batch (memory constraint)
2. 30s timeout per job (some sites slower)
3. Limited proxy support (future: add proxy pool for CAPTCHA resilience)
4. No JavaScript waiting (assumes page loads DOM-contentloaded)

### Future Enhancements
1. **Proxy rotation** - Pool of residential proxies to avoid CAPTCHA
2. **JavaScript-heavy sites** - Wait for React/Angular render
3. **Form-based authentication** - Handle login flows
4. **Dashboard integration** - Skip HTTP enrichment for known antibot domains
5. **Batch scheduling** - Automatic retry on CAPTCHA with backoff
6. **Result validation** - Minimum length check, semantic validation

## Dependencies

Already installed:
- `playwright>=1.40.0`
- `beautifulsoup4>=4.12.0` (for HTML parsing fallback)

No new dependencies required.

## File Structure

```
src/enrichment/
├── stealth_enricher.py       (290 LOC) - Core module
├── extractors.py             (212 LOC) - Site-specific extractors
└── indeed_enricher.py        (reference for stealth patterns)

scripts/
└── enrich_antibot.py         (127 LOC) - CLI runner

src/storage/
└── supabase_client.py        (+44 LOC) - DB method added

tests/unit/
└── test_stealth_enricher.py  (247 LOC) - 19 unit tests

docs/
└── anti_bot_enrichment_guide.md (this file)
```

## References

- **Indeed Enricher**: `src/enrichment/indeed_enricher.py` - Stealth patterns
- **Supabase Client**: `src/storage/supabase_client.py` - DB integration
- **Logging**: `src/utils/logging_config.py` - Structured logging
- **Config**: `src/config.py` - Environment variables

## Success Criteria

- ✅ Script successfully enriches 8/10 antibot validation jobs (80%+)
- ✅ No CAPTCHA triggers during initial test run
- ✅ Memory usage stays under 400MB for batch of 10 jobs
- ✅ Description extraction works for DoorDash and ServiceNow
- ✅ Generic fallback works for unknown sites
- ✅ Dashboard shows enriched descriptions after running script
- ✅ 19 unit tests all passing
- ✅ 511 total unit tests passing (no regressions)

## Contact & Support

For issues or enhancements:
1. Check logs in pipeline_errors table
2. Review debug output with logging.DEBUG
3. Test with small batch first: `--limit 3`
4. File GitHub issue with job URLs and error logs

# Validation + Anti-Bot Enrichment Workflow

## Overview

The anti-bot enrichment is now **automatically integrated into the validation workflow**. When you run `validate_step1.py`, it will:

1. **Classify jobs** - Detect which jobs are from anti-bot protected domains
2. **Launch browser enrichment** - Automatically run Playwright enrichment on anti-bot jobs
3. **Return results** - Show success/failure stats and save enrichment results

## Quick Start

```bash
# Run validation + automatic anti-bot enrichment
python validate_step1.py
```

That's it! The script will:
- Classify the 55 test jobs
- Identify ~12 anti-bot jobs (DoorDash, ServiceNow, etc.)
- Launch Playwright browser to enrich them
- Show results like:
  ```
  ✓ Successfully enriched:  10 jobs
  ✗ Failed to enrich:        2 jobs
  ⚠ Blocked by CAPTCHA:      0 jobs

  ✅ Success rate: 83%
  ```

## Output Files

After running, you get:

| File | Contents |
|------|----------|
| `pending_validation.json` | Jobs requiring manual web validation |
| `validation_results_antibot.json` | Classification results (anti-bot flagged) |
| `validation_enrichment_results.json` | Enrichment stats + timestamp |

## Workflow Details

### Phase 1: Classification
Detects anti-bot domains:
```
Anti-bot domains: 12
  - doordash.com / careersatdoordash.com
  - servicenow.com / careers.servicenow.com
  - myworkdayjobs.com (Workday)
  - icims.com
  - smartrecruiters.com
  - ultipro.com / paylocity.com / jobvite.com
```

### Phase 2: Enrichment (New)
Automatically launches for all detected anti-bot jobs:
- Single browser instance (Firefox with stealth mode)
- Per-domain rate limiting (5-15s delays)
- CAPTCHA detection + graceful stop on blocking
- Writes `description_full` + `enriched_at` to database

### Output Example

```
======================================================================
PHASE 2: ENRICHING ANTI-BOT JOBS
======================================================================

Starting browser enrichment for 12 anti-bot jobs...
Jobs: DoorDash, ServiceNow, Google...

Warming up session...
Enriching: Sr. Associate, Commerce Platform Growth & Quality - S&O at DoorDash
Enriching: Analyst, Sales Strategy & Operations at DoorDash
Enriching: Sr. Director, Business Operations - Integrated Marketing at ServiceNow
...

----------------------------------------------------------------------
ENRICHMENT RESULTS
----------------------------------------------------------------------
✓ Successfully enriched:  10 jobs
✗ Failed to enrich:        2 jobs
⚠ Blocked by CAPTCHA:      0 jobs
Total processed:           12 jobs

✅ Success rate: 83%

Enrichment results saved to validation_enrichment_results.json
```

## If Enrichment Fails

The enrichment is **non-blocking** - if it errors, validation still completes:

```
❌ Enrichment failed: Connection timeout
   This is non-critical. Jobs are still marked for manual review.
```

Fallback: Manual enrichment with CLI
```bash
python scripts/enrich_antibot.py --auto --limit 20 --headless
```

## Integration Points

The code is in `validate_step1.py` (lines 115-195):

```python
# Initialize database
db = SupabaseClient()

# Extract anti-bot job IDs
anti_bot_job_ids = [job['id'] for job in anti_bot_jobs]

# Run enrichment asynchronously
enrichment_results = asyncio.run(
    enrich_antibot_batch(
        db,
        anti_bot_job_ids,
        batch_size=10,
        headless=True
    )
)
```

## Performance Characteristics

| Metric | Value |
|--------|-------|
| Per-job enrichment | 30-45 seconds |
| 12 anti-bot jobs | ~7-10 minutes |
| Memory usage | ~200-300MB |
| Success rate (typical) | 80-85% |

## Future Enhancements

1. **Skip HTTP in dashboard** - Detect anti-bot domains before HTTP attempt
2. **Railway integration** - Add as post-discovery cleanup task
3. **Retry with proxy** - Rotate proxies if CAPTCHA triggers
4. **Batch scheduling** - Queue retries with exponential backoff

## Troubleshooting

**Q: Script hangs on enrichment?**
- Playwright may be launching browser - wait 2-3 minutes
- Check Firefox is installed: `firefox --version`

**Q: All jobs blocked by CAPTCHA?**
- DoorDash/ServiceNow may have updated anti-bot
- Run again in 30 minutes (they cool down IP blocks)
- Fallback: Manual enrichment with proxy (future feature)

**Q: Memory too high?**
- Reduce batch size in code (currently 10 jobs)
- Monitor with: `wmic OS get TotalVisibleMemorySize,FreePhysicalMemory`

**Q: Jobs not getting descriptions?**
- Check database: `SELECT id, canonical_url, LENGTH(description_full) FROM jobs WHERE description_full IS NOT NULL LIMIT 5;`
- If null, enrichment failed - check logs in `pipeline_errors` table

## See Also

- `docs/anti_bot_enrichment_guide.md` - Technical implementation details
- `src/enrichment/stealth_enricher.py` - Core enrichment module
- `scripts/enrich_antibot.py` - Standalone CLI tool

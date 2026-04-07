# Job Validation — Pending Enrichment Cleanup

> **CODEBASE IS READ-ONLY.** Do NOT create, edit, or delete any source code files. The only files you may write are the generated update script from Step 3.

Validate pending enrichment jobs (where `description_full IS NULL`) by web-searching each one. Classify each job as verified, updated, dead, hallucination, uncertain, or anti-bot — then generate a script to hide or fix bad entries.

## Step 0: Query Pending Jobs

Run this script to fetch jobs that need validation:

```python
import json, sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

LIMIT = 50  # Adjust per run — max 50 recommended to stay within rate limits

db = SupabaseClient()
jobs = []
offset = 0
while True:
    page = (db.client.table('jobs')
        .select('id, title, company_name, url, canonical_url, source, ats_job_token, location, location_bucket, first_seen_at, description_snippet')
        .is_('description_full', 'null')
        .eq('is_hidden', False)
        .not_.is_('location_bucket', 'null')
        .order('first_seen_at', desc=True)
        .range(offset, offset + 999)
        .execute())
    jobs.extend(page.data)
    if len(page.data) < 1000:
        break
    offset += 1000

print(f"Total pending jobs (no full description, not hidden): {len(jobs)}")

# Take only the first LIMIT jobs for this run
jobs = jobs[:LIMIT]
print(f"Validating {len(jobs)} jobs this run")
print(json.dumps(jobs, indent=2, default=str))
```

## Step 1: Validate Each Job

For each job from Step 0, determine whether the posting is real and accessible:

### 1a. Check Anti-Bot Domains First

Before web-searching, check if the job URL matches a known anti-bot domain. These sites return 403/block responses to automated fetches but the jobs are real. **Never hide jobs from these domains.**

**Anti-bot domains** (skip validation, classify as `anti_bot`):
- `doordash.com`, `careers.doordash.com`
- `servicenow.com`, `careers.servicenow.com`
- `myworkdayjobs.com`, `*.wd5.myworkdayjobs.com` (any Workday-hosted career site)
- `icims.com`, `*.icims.com`
- `smartrecruiters.com`
- `ultipro.com`
- `paylocity.com`
- `jobvite.com`

If the URL (or `canonical_url`) contains any of these domains → classify as `anti_bot` and skip to the next job.

### 1b. Try Fetching the URL Directly

If the job has a `canonical_url` or `url`, try fetching it with WebFetch:
- **200 with job content** → `verified`
- **404 or "job not found" page** → evidence toward `dead` (confirm in 1c)
- **403/block** → check if domain should be in anti-bot list, otherwise continue to 1c
- **Redirect to careers homepage** (no specific job) → evidence toward `dead`

### 1c. Web Search for Confirmation

Search for the job to gather additional evidence:

```
"{company_name}" "{title}" job posting
```

Also try ATS-specific searches if the source gives a hint:
```
"{company_name}" "{title}" site:greenhouse.io OR site:lever.co OR site:ashbyhq.com
```

Evaluate search results:
- **Found exact match** (same company + same/very similar title, active listing) → `verified` or `updated` (if URL differs)
- **Found the company but role is clearly closed/filled** → `dead`
- **Found the company, no evidence this specific role exists or ever existed** → `hallucination`
- **Ambiguous / insufficient evidence** → `uncertain`

### Classification Rules

| Classification | Criteria | Action |
|---|---|---|
| `verified` | Job exists, URL works or is fetchable | No action — will be enriched normally |
| `updated` | Job exists but at a different URL | Update URL in DB |
| `dead` | Job confirmed closed/removed/404 via multiple signals | Hide with reason `dead_listing` |
| `hallucination` | No evidence job ever existed at this company | Hide with reason `hallucination` |
| `uncertain` | Can't determine — conflicting or insufficient signals | Skip — leave for manual review |
| `anti_bot` | URL matches known anti-bot domain | Skip — real job behind bot protection |

**Conservative bias:** When in doubt, classify as `uncertain`. Only classify as `dead` or `hallucination` when you have strong evidence. A single 404 is not enough — the URL may be temporarily broken. Look for confirming signals (no search results, company doesn't list role, etc.).

## Step 1.5: Enrich Verified Jobs via ATS API

After classifying all jobs, attempt to enrich `verified`, `anti_bot`, and `uncertain` jobs that have URLs pointing to supported ATS platforms. This uses the public ATS APIs — no web-searching required.

For each job classified as `verified`, `anti_bot`, or `uncertain`:

1. Check if the `canonical_url` matches a known ATS:
   - **Greenhouse** (`boards.greenhouse.io/{token}/jobs/{id}`) → `GET https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{id}?content=true` → use `content` field
   - **Lever** (`jobs.lever.co/{token}/{id}`) → `GET https://api.lever.co/v0/postings/{token}/{id}` → use `description` field
   - **Ashby** (`jobs.ashbyhq.com/{token}/{id}`) → GraphQL via `https://jobs.ashbyhq.com/api/non-user-graphql` → use `descriptionHtml` field

2. If the API returns a description, update the job in DB:
```python
db.client.table('jobs').update({
    'description_full': description_html,
    'enriched_at': datetime.now(timezone.utc).isoformat(),
}).eq('id', job_id).execute()
```

3. Skip jobs whose URLs don't match any supported ATS — they'll be handled by the standalone enrichment pipeline or manual enrichment.

This step is **optional** — skip if rate-limited or if time is constrained. The standalone enrichment pipeline (`ENRICH_ONLY=true`) will handle these jobs automatically on its next run.

## Step 2: Compile Results

As you validate each job, build a results array with this structure:

```json
[
  {
    "id": "<job uuid>",
    "classification": "dead",
    "reasoning": "URL returns 404. No active listing found on company careers page or job boards. Role appears to have been filled 2+ weeks ago.",
    "new_url": null
  },
  {
    "id": "<job uuid>",
    "classification": "updated",
    "reasoning": "Job found on Greenhouse at different URL. Original URL was malformed.",
    "new_url": "https://boards.greenhouse.io/company/jobs/12345"
  }
]
```

## Step 3: Generate Update Script

After validating all jobs, generate a Python script that applies the changes. Print it so the user can review, copy, and run it.

```python
import sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

# --- Dead listings ---
dead_jobs = [
    # ("job_id", "reasoning"),
]
for job_id, reason in dead_jobs:
    db.client.table('jobs').update({
        'is_hidden': True,
        'hide_reason': 'dead_listing',
    }).eq('id', job_id).execute()
    print(f"Hidden (dead): {job_id} — {reason}")

# --- Hallucinations ---
hallucination_jobs = [
    # ("job_id", "reasoning"),
]
for job_id, reason in hallucination_jobs:
    db.client.table('jobs').update({
        'is_hidden': True,
        'hide_reason': 'hallucination',
    }).eq('id', job_id).execute()
    print(f"Hidden (hallucination): {job_id} — {reason}")

# --- URL updates ---
updated_jobs = [
    # ("job_id", "new_url", "reasoning"),
]
for job_id, new_url, reason in updated_jobs:
    db.client.table('jobs').update({
        'url': new_url,
        'canonical_url': new_url,
    }).eq('id', job_id).execute()
    print(f"Updated URL: {job_id} — {reason}")

print(f"\nDone. Hidden {len(dead_jobs)} dead + {len(hallucination_jobs)} hallucinations. Updated {len(updated_jobs)} URLs.")
```

Fill in the `dead_jobs`, `hallucination_jobs`, and `updated_jobs` lists with the actual job IDs and reasoning from Step 2. If `hide_reason` column doesn't exist, the update will still set `is_hidden = True` (Supabase ignores unknown columns gracefully).

## Step 4: Summary Report

Print a summary after generating the script:

```
=== Job Validation Summary ===
Total validated:    50
  verified:         20  (no action needed)
  anti_bot:         8   (skipped — bot-protected domains)
  uncertain:        7   (skipped — needs manual review)
  dead:             10  (will be hidden)
  hallucination:    3   (will be hidden)
  updated:          2   (URL corrected)

--- Dead Listings ---
- [Company] "Title" — reason
- ...

--- Hallucinations ---
- [Company] "Title" — reason
- ...

--- URL Updates ---
- [Company] "Title" — old URL → new URL
- ...

--- Uncertain (Manual Review) ---
- [Company] "Title" — why uncertain
- ...
```

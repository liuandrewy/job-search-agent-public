# Browser Enrichment — Grab Missing Job Descriptions

> **CODEBASE IS READ-ONLY.** Do NOT create, edit, or delete any source code files.

Enrich jobs missing descriptions by trying ATS APIs first, then using Playwright browser automation for the rest. For hard cases, use your ability to read page snapshots to intelligently extract descriptions.

## Step 0: Query Enrichment Candidates

```python
import json, sys, os
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

LIMIT = 30  # Max jobs per run

db = SupabaseClient()
jobs = []
offset = 0
while True:
    page = (db.client.table('jobs')
        .select('id, title, company_name, canonical_url, source, enrichment_failure_reason, enriched_at')
        .is_('description_full', 'null')
        .eq('is_hidden', False)
        .eq('triage_verdict', 'PASS')
        .order('first_seen_at', desc=True)
        .range(offset, offset + 999)
        .execute())
    jobs.extend(page.data)
    if len(page.data) < 1000:
        break
    offset += 1000

# Exclude jobs already marked Closed or without a URL
jobs = [j for j in jobs
        if j.get('canonical_url')
        and not (j.get('enrichment_failure_reason') or '').startswith('Closed')]

print(f"Total enrichment candidates: {len(jobs)}")
jobs = jobs[:LIMIT]
print(f"Processing {len(jobs)} jobs this run")
print(json.dumps(jobs, indent=2, default=str))
```

## Step 1: ATS API Fast Pass

Before touching the browser, try public ATS APIs. This is fast and reliable.

```python
import requests, json, re, sys, os
from datetime import datetime, timezone
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

# Paste the jobs list from Step 0 here
jobs = []  # <-- REPLACE with Step 0 output

def try_greenhouse(url):
    m = re.search(r'boards\.greenhouse\.io/([^/]+)/jobs/(\d+)', url)
    if not m: return None
    token, jid = m.groups()
    r = requests.get(f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{jid}?content=true', timeout=10)
    return r.json().get('content') if r.status_code == 200 else None

def try_lever(url):
    m = re.search(r'jobs\.lever\.co/([^/]+)/([a-f0-9-]+)', url)
    if not m: return None
    token, jid = m.groups()
    r = requests.get(f'https://api.lever.co/v0/postings/{token}/{jid}', timeout=10)
    return r.json().get('description') if r.status_code == 200 else None

def try_ashby(url):
    m = re.search(r'jobs\.ashbyhq\.com/([^/?]+)/([a-f0-9-]+)', url)
    if not m: return None
    token, jid = m.groups()
    r = requests.post('https://jobs.ashbyhq.com/api/non-user-graphql', json={
        'operationName': 'ApiJobPosting',
        'variables': {'organizationHostedJobsPageName': token, 'jobPostingId': jid},
        'query': '''query ApiJobPosting($organizationHostedJobsPageName: String!, $jobPostingId: String!) {
            jobPosting(organizationHostedJobsPageName: $organizationHostedJobsPageName, jobPostingId: $jobPostingId) {
                descriptionHtml
            }
        }'''
    }, timeout=10)
    if r.status_code == 200:
        return (r.json().get('data') or {}).get('jobPosting', {}).get('descriptionHtml')
    return None

api_enriched = []
remaining = []

for job in jobs:
    url = job['canonical_url']
    desc = None
    if 'greenhouse.io' in url: desc = try_greenhouse(url)
    elif 'lever.co' in url: desc = try_lever(url)
    elif 'ashbyhq.com' in url: desc = try_ashby(url)

    if desc and len(desc) > 100:
        db.client.table('jobs').update({
            'description_full': desc[:50000],
            'enriched_at': datetime.now(timezone.utc).isoformat(),
            'enrichment_failure_reason': None,
        }).eq('id', job['id']).execute()
        api_enriched.append(job)
        print(f"[API OK] {job['company_name']} - {job['title']} ({len(desc)} chars)")
    else:
        remaining.append(job)

print(f"\nAPI pass: {len(api_enriched)} enriched, {len(remaining)} remaining for browser")
print(json.dumps(remaining, indent=2, default=str))
```

## Step 1.5: BuiltIn Batch Fast Path

BuiltIn pages are behind Cloudflare and require a real browser, but they all share the same DOM structure. Instead of processing them one-by-one through the browser agent flow (which eats context), offload them to a Python script that runs headlessly via CDP.

**Separate BuiltIn jobs from the remaining list:**

```python
builtin_jobs = [j for j in remaining if 'builtin' in (j.get('source') or '').lower()
                or 'builtinaustin.com' in (j.get('canonical_url') or '')
                or 'builtinchicago.com' in (j.get('canonical_url') or '')
                or 'builtinnyc.com' in (j.get('canonical_url') or '')
                or 'builtinsf.com' in (j.get('canonical_url') or '')
                or 'builtinseattle.com' in (j.get('canonical_url') or '')
                or 'builtin.com/job' in (j.get('canonical_url') or '')]
remaining = [j for j in remaining if j not in builtin_jobs]
print(f"BuiltIn jobs: {len(builtin_jobs)} (will use batch script)")
print(f"Other jobs for browser: {len(remaining)}")
```

**If there are BuiltIn jobs, write the queue and launch the script:**

```python
import json, subprocess
if builtin_jobs:
    with open('_builtin_enrich_queue.json', 'w') as f:
        json.dump(builtin_jobs, f, indent=2)
    print(f"Wrote {len(builtin_jobs)} BuiltIn jobs to queue. Launching batch enricher...")
```

Then launch via Bash with `run_in_background: true`:
```bash
cd "<project-root>" && python scripts/enrich_builtin.py --queue _builtin_enrich_queue.json --delay 2
```

**Continue to Step 2 for non-BuiltIn jobs.** The BuiltIn script runs in the background.

**After Step 2 is done (or periodically), check BuiltIn progress:**

```python
import json, os
if os.path.exists('_builtin_enrich_results.json'):
    with open('_builtin_enrich_results.json') as f:
        r = json.load(f)
    ok = sum(1 for x in r if x['status'] == 'ok')
    closed = sum(1 for x in r if x['status'] == 'closed')
    errors = sum(1 for x in r if x['status'] in ('error', 'no_jd'))
    total = len(builtin_jobs) if 'builtin_jobs' in dir() else '?'
    print(f"BuiltIn progress: {len(r)}/{total} processed | {ok} enriched, {closed} closed, {errors} failed")
    if errors:
        for x in [x for x in r if x['status'] in ('error', 'no_jd')][:5]:
            print(f"  {x['status']}: {x['title'][:50]} — {x.get('error', 'no JD found')[:60]}")
else:
    print("BuiltIn results file not found — script may still be starting up")
```

Include BuiltIn results in the Step 4 summary report.

## Step 2: Browser Enrichment

For each job remaining after Step 1 **and** Step 1.5 (non-BuiltIn jobs only), use the Playwright browser tools.

### Per-job workflow:

1. **Navigate** to the job's `canonical_url` (prepend `https://` if missing)

2. **Wait** 3 seconds for dynamic content to load

3. **Try JS extraction first** — run this via `browser_evaluate`:
```javascript
() => {
    const jsonLd = document.querySelector('script[type="application/ld+json"]');
    if (jsonLd) {
        try {
            let d = JSON.parse(jsonLd.textContent);
            if (Array.isArray(d)) d = d.find(x => x.description) || d[0];
            if (d.description && d.description.length > 100) return {ok: true, text: d.description, src: 'json-ld'};
        } catch(e) {}
    }
    for (const sel of ['[data-testid="job-description"]','.job-description','#job-description',
        '[class*="jobDescription"]','[class*="posting-description"]',
        '[data-automation-id="jobPostingDescription"]','article','main']) {
        const el = document.querySelector(sel);
        if (el && el.innerText.length > 200) return {ok: true, text: el.innerText, src: sel};
    }
    const body = document.body.innerText.substring(0, 2000).toLowerCase();
    if (/job\s+not\s+found|position.*closed|no longer.*available|page not found|404|this role is no longer/.test(body))
        return {ok: false, closed: true};
    return {ok: false, closed: false};
}
```

4. **If JS found a description** (`ok: true`): save the `text` value. Move on.

5. **If JS detected closed** (`closed: true`): mark as closed. Move on.

6. **If JS found nothing**: take a `browser_snapshot` and read the page yourself.
   - Look for the job description — usually under headings like "About the Role", "What You'll Do", "Responsibilities", "Requirements", "Qualifications"
   - Ignore navigation bars, footers, sidebars, cookie banners, "Apply" button sections
   - If you find the description, extract the full text
   - If the page is clearly a 404, careers homepage, or "position filled" page, mark as closed
   - If you can't determine anything useful, mark as failed

### Extraction guidelines

- **Good description**: Contains responsibilities, requirements/qualifications, and is 200+ characters
- **Closed signals**: "Job not found", "no longer available", "position has been filled", redirect to generic careers page, 404 page
- **Anti-bot signals**: CAPTCHA, "verify you are human", blank page with only scripts. Mark as `anti_bot` not `closed`
- **Too short** (<200 chars): Likely not a real description — mark as failed

### Collect results as you go

Keep three lists in your working memory:
- `enriched`: `[(job_id, description_text, company, title), ...]`
- `closed`: `[(job_id, reason, company, title), ...]`
- `failed`: `[(job_id, reason, company, title), ...]`

### Write results to DB after every 10 jobs (or at end):

```python
import sys, os
from datetime import datetime, timezone
sys.path.insert(0, os.getcwd())
from src.storage.supabase_client import SupabaseClient

db = SupabaseClient()

enriched = [
    # ("job-uuid", "Full description text here..."),
]
closed = [
    # ("job-uuid", "Job posting no longer available"),
]
failed = [
    # ("job-uuid", "Could not extract description — anti-bot page"),
]

for job_id, desc in enriched:
    db.client.table('jobs').update({
        'description_full': desc[:50000],
        'enriched_at': datetime.now(timezone.utc).isoformat(),
        'enrichment_failure_reason': None,
    }).eq('id', job_id).execute()
    print(f"[ENRICHED] {job_id}")

for job_id, reason in closed:
    db.client.table('jobs').update({
        'enrichment_failure_reason': f"Closed: {reason} verified {datetime.now().strftime('%Y-%m-%d')}",
        'enriched_at': datetime.now(timezone.utc).isoformat(),
    }).eq('id', job_id).execute()
    print(f"[CLOSED] {job_id}")

for job_id, reason in failed:
    db.client.table('jobs').update({
        'enrichment_failure_reason': f"Browser: {reason}",
        'enriched_at': datetime.now(timezone.utc).isoformat(),
    }).eq('id', job_id).execute()
    print(f"[FAILED] {job_id}")

print(f"\nBatch done: {len(enriched)} enriched, {len(closed)} closed, {len(failed)} failed")
```

## Step 3: Close Browser

After all jobs are processed, close the browser with `browser_close`.

## Step 4: Summary Report

Print a final summary:

```
=== Browser Enrichment Summary ===
API enriched:       X
BuiltIn enriched:   B (via batch script)
BuiltIn closed:     C
Browser enriched:   Y
Closed:             Z
Failed:             W
Total processed:    X+B+C+Y+Z+W of LIMIT

--- Enriched (API) ---
- [Company] "Title" — X chars

--- Enriched (BuiltIn batch) ---
- B jobs enriched, C closed, F failed (see _builtin_enrich_results.json for details)

--- Enriched (Browser) ---
- [Company] "Title" — X chars (source: json-ld / selector / snapshot)
...

--- Closed ---
- [Company] "Title" — reason
...

--- Failed ---
- [Company] "Title" — reason
...
```

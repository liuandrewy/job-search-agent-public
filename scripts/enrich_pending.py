#!/usr/bin/env python3
"""Enrich 140 pending jobs that were skipped by the pipeline.

These jobs have valid Greenhouse/Ashby/Lever/Workday URLs but were never
enriched because:
1. discovery_sprint jobs were inserted without passes_title_filter
2. The Ashby enricher filters on source='ashby_api', missing discovery_sprint jobs
3. Workday enrichment only works inline during discovery
4. 'Other' URLs (Meta, DoorDash, Glassdoor, etc.) had no enrichment path

Strategy:
- Greenhouse (44): Direct API calls per job
- Ashby (37): GraphQL API per posting
- Lever (3): Direct API calls per posting
- Workday (14): HTTP fetch with externalPath extraction
- Other (42): Playwright browser fallback
"""

import json
import os
import re
import sys
import time
import requests
from datetime import datetime, timezone
from urllib.parse import urlparse

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

SUPABASE_ACCESS_TOKEN = os.environ['SUPABASE_ACCESS_TOKEN']
SUPABASE_API = 'https://api.supabase.com/v1/projects/your-project-ref/database/query'
HEADERS = {
    'Authorization': f'Bearer {SUPABASE_ACCESS_TOKEN}',
    'Content-Type': 'application/json',
}

def sql(query):
    """Execute SQL against Supabase."""
    r = requests.post(SUPABASE_API, headers=HEADERS, json={'query': query})
    return r.json()


def escape_sql(s):
    """Escape single quotes for SQL."""
    return s.replace("'", "''") if s else ''


def save_enrichment(job_id, description_html):
    """Write enriched description to DB."""
    desc = escape_sql(description_html[:50000])
    result = sql(f"""
        UPDATE jobs
        SET description_full = '{desc}',
            enriched_at = NOW(),
            enrichment_failure_reason = NULL
        WHERE id = '{job_id}'
        RETURNING id, title, company_name
    """)
    return result


def mark_failed(job_id, reason):
    """Mark a job as failed enrichment."""
    reason_esc = escape_sql(reason[:500])
    sql(f"""
        UPDATE jobs
        SET enrichment_failure_reason = '{reason_esc}'
        WHERE id = '{job_id}'
    """)


def mark_closed(job_id, reason="Closed: posting no longer available"):
    """Mark a job as closed."""
    reason_esc = escape_sql(reason[:500])
    sql(f"""
        UPDATE jobs
        SET enrichment_failure_reason = '{reason_esc}',
            is_hidden = true
        WHERE id = '{job_id}'
    """)


# ─── Greenhouse Enrichment ───────────────────────────────────────────
def enrich_greenhouse(jobs):
    """Enrich Greenhouse jobs via boards API."""
    print(f"\n{'='*60}")
    print(f"GREENHOUSE: {len(jobs)} jobs")
    print(f"{'='*60}")

    enriched = 0
    closed = 0
    failed = 0

    for i, job in enumerate(jobs):
        url = job['canonical_url']
        title = job['title']
        company = job['company_name']

        # Extract token and job_id from URL
        # Pattern: /boards/{token}/jobs/{id} or /job-boards/{token}/jobs/{id}
        match = re.search(r'(?:boards?|job-boards?)\.greenhouse\.io/(\w+)/jobs/(\d+)', url)
        if not match:
            # Try boards-api pattern
            match = re.search(r'/(\w+)/jobs/(\d+)', url)
        if not match:
            print(f"  [{i+1}] SKIP {company} - {title} (can't parse URL)")
            mark_failed(job['id'], 'Cannot parse Greenhouse URL')
            failed += 1
            continue

        token, job_id = match.group(1), match.group(2)

        try:
            resp = requests.get(
                f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job_id}',
                params={'content': 'true'},
                timeout=15,
            )

            if resp.status_code == 200:
                data = resp.json()
                content = data.get('content', '')
                if content and len(content) > 50:
                    save_enrichment(job['id'], content)
                    enriched += 1
                    print(f"  [{i+1}] OK {company} - {title} ({len(content)} chars)")
                else:
                    print(f"  [{i+1}] EMPTY {company} - {title}")
                    mark_failed(job['id'], 'Greenhouse API returned empty content')
                    failed += 1
            elif resp.status_code == 404:
                print(f"  [{i+1}] CLOSED {company} - {title} (404)")
                mark_closed(job['id'], 'Closed: Greenhouse 404 not found')
                closed += 1
            else:
                print(f"  [{i+1}] FAIL {company} - {title} (HTTP {resp.status_code})")
                mark_failed(job['id'], f'Greenhouse API HTTP {resp.status_code}')
                failed += 1
        except Exception as e:
            print(f"  [{i+1}] ERROR {company} - {title}: {e}")
            mark_failed(job['id'], str(e)[:500])
            failed += 1

        time.sleep(0.3)

    print(f"\nGreenhouse: {enriched} enriched, {closed} closed, {failed} failed")
    return enriched, closed, failed


# ─── Ashby Enrichment ────────────────────────────────────────────────
def enrich_ashby(jobs):
    """Enrich Ashby jobs via GraphQL API."""
    print(f"\n{'='*60}")
    print(f"ASHBY: {len(jobs)} jobs")
    print(f"{'='*60}")

    graphql_url = 'https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobPosting'
    enriched = 0
    closed = 0
    failed = 0

    for i, job in enumerate(jobs):
        url = job['canonical_url']
        title = job['title']
        company = job['company_name']

        # Extract token and posting ID from URL
        # Pattern: jobs.ashbyhq.com/{token}/{posting_id}
        match = re.search(r'jobs\.ashbyhq\.com/([^/]+)/([0-9a-f-]{36})', url)
        if not match:
            # Some URLs are just the board URL without a posting ID
            # Try to find token at least
            match_token = re.search(r'jobs\.ashbyhq\.com/([^/]+)', url)
            if match_token:
                print(f"  [{i+1}] SKIP {company} - {title} (board URL only, no posting ID)")
                mark_failed(job['id'], 'Ashby URL has no posting ID')
            else:
                print(f"  [{i+1}] SKIP {company} - {title} (can\'t parse URL)")
                mark_failed(job['id'], 'Cannot parse Ashby URL')
            failed += 1
            continue

        token = match.group(1)
        posting_id = match.group(2)

        try:
            resp = requests.post(
                graphql_url,
                json={
                    'operationName': 'ApiJobPosting',
                    'variables': {
                        'organizationHostedJobsPageName': token,
                        'jobPostingId': posting_id,
                    },
                    'query': '''query ApiJobPosting($organizationHostedJobsPageName: String!, $jobPostingId: String!) {
                        jobPosting(organizationHostedJobsPageName: $organizationHostedJobsPageName, jobPostingId: $jobPostingId) {
                            id
                            descriptionHtml
                        }
                    }'''
                },
                timeout=15
            )

            if resp.status_code == 200:
                data = resp.json()
                posting = data.get('data', {}).get('jobPosting')
                if posting and posting.get('descriptionHtml'):
                    desc = posting['descriptionHtml']
                    if len(desc) > 50:
                        save_enrichment(job['id'], desc)
                        enriched += 1
                        print(f"  [{i+1}] OK {company} - {title} ({len(desc)} chars)")
                    else:
                        print(f"  [{i+1}] EMPTY {company} - {title}")
                        mark_failed(job['id'], 'Ashby API returned empty description')
                        failed += 1
                else:
                    # Posting not found = closed
                    print(f"  [{i+1}] CLOSED {company} - {title} (null posting)")
                    mark_closed(job['id'], 'Closed: Ashby posting not found')
                    closed += 1
            else:
                print(f"  [{i+1}] FAIL {company} - {title} (HTTP {resp.status_code})")
                mark_failed(job['id'], f'Ashby API HTTP {resp.status_code}')
                failed += 1
        except Exception as e:
            print(f"  [{i+1}] ERROR {company} - {title}: {e}")
            mark_failed(job['id'], str(e)[:500])
            failed += 1

        time.sleep(0.3)

    print(f"\nAshby: {enriched} enriched, {closed} closed, {failed} failed")
    return enriched, closed, failed


# ─── Lever Enrichment ────────────────────────────────────────────────
def enrich_lever(jobs):
    """Enrich Lever jobs via postings API."""
    print(f"\n{'='*60}")
    print(f"LEVER: {len(jobs)} jobs")
    print(f"{'='*60}")

    enriched = 0
    closed = 0
    failed = 0

    for i, job in enumerate(jobs):
        url = job['canonical_url']
        title = job['title']
        company = job['company_name']

        # Extract token and job_id from URL
        # Pattern: jobs.lever.co/{token}/{job_id}
        match = re.search(r'jobs\.lever\.co/([^/]+)/([0-9a-f-]{36})', url)
        if not match:
            # Some URLs are just board URLs
            print(f"  [{i+1}] SKIP {company} - {title} (board URL only)")
            mark_failed(job['id'], 'Lever URL has no posting ID')
            failed += 1
            continue

        token = match.group(1)
        job_id = match.group(2)

        try:
            resp = requests.get(
                f'https://api.lever.co/v0/postings/{token}/{job_id}',
                timeout=15,
            )

            if resp.status_code == 200:
                data = resp.json()
                desc_html = data.get('description', '') or data.get('descriptionPlain', '')
                # Also get lists (requirements, qualifications, etc.)
                lists = data.get('lists', [])
                for lst in lists:
                    list_text = lst.get('text', '')
                    list_content = lst.get('content', '')
                    if list_text:
                        desc_html += f'<h3>{list_text}</h3>'
                    if list_content:
                        desc_html += list_content

                if desc_html and len(desc_html) > 50:
                    save_enrichment(job['id'], desc_html)
                    enriched += 1
                    print(f"  [{i+1}] OK {company} - {title} ({len(desc_html)} chars)")
                else:
                    print(f"  [{i+1}] EMPTY {company} - {title}")
                    mark_failed(job['id'], 'Lever API returned empty description')
                    failed += 1
            elif resp.status_code == 404:
                print(f"  [{i+1}] CLOSED {company} - {title} (404)")
                mark_closed(job['id'], 'Closed: Lever 404 not found')
                closed += 1
            else:
                print(f"  [{i+1}] FAIL {company} - {title} (HTTP {resp.status_code})")
                mark_failed(job['id'], f'Lever API HTTP {resp.status_code}')
                failed += 1
        except Exception as e:
            print(f"  [{i+1}] ERROR {company} - {title}: {e}")
            mark_failed(job['id'], str(e)[:500])
            failed += 1

        time.sleep(0.3)

    print(f"\nLever: {enriched} enriched, {closed} closed, {failed} failed")
    return enriched, closed, failed


# ─── Workday Enrichment ──────────────────────────────────────────────
def enrich_workday(jobs):
    """Enrich Workday jobs by fetching the job page directly."""
    print(f"\n{'='*60}")
    print(f"WORKDAY: {len(jobs)} jobs")
    print(f"{'='*60}")

    enriched = 0
    closed = 0
    failed = 0

    for i, job in enumerate(jobs):
        url = job['canonical_url']
        title = job['title']
        company = job['company_name']

        # Workday URLs look like:
        # https://{company}.wd5.myworkdayjobs.com/en-US/{board}/job/{path}/{id}
        # We can try fetching the API endpoint

        # Extract the Workday host and path
        parsed = urlparse(url if url.startswith('http') else f'https://{url}')
        host = parsed.netloc
        path = parsed.path

        # Try Workday API endpoint for job details
        # The API is at the same host with /wday/cxs/{tenant}/{board}/job/{id}
        match = re.search(r'([\w-]+)\.wd\d+\.myworkdayjobs\.com', host)
        if not match:
            # Try jobs.{company}.com pattern (e.g., jobs.dell.com)
            # These often use a different API pattern
            print(f"  [{i+1}] SKIP {company} - {title} (non-standard Workday URL)")
            mark_failed(job['id'], 'Non-standard Workday URL')
            failed += 1
            continue

        tenant = match.group(1)

        # Extract WD number
        wd_match = re.search(r'\.wd(\d+)\.', host)
        wd_num = wd_match.group(1) if wd_match else '5'

        # Extract board and external path from the URL
        # Pattern: /en-US/{board}/job/{...}/{external_id}
        path_match = re.search(r'/(?:en-US/)?([^/]+)/job/(.+)', path)
        if not path_match:
            print(f"  [{i+1}] SKIP {company} - {title} (can't parse Workday path)")
            mark_failed(job['id'], 'Cannot parse Workday path')
            failed += 1
            continue

        board = path_match.group(1)
        external_path = path_match.group(2)

        api_url = f'https://{host}/wday/cxs/{tenant}/{board}/job/{external_path}'

        try:
            resp = requests.get(
                api_url,
                headers={
                    'Accept': 'application/json',
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                },
                timeout=15,
            )

            if resp.status_code == 200:
                data = resp.json()
                # Workday API returns jobPostingInfo.jobDescription
                job_info = data.get('jobPostingInfo', {})
                desc = job_info.get('jobDescription', '')

                if desc and len(desc) > 50:
                    save_enrichment(job['id'], desc)
                    enriched += 1
                    print(f"  [{i+1}] OK {company} - {title} ({len(desc)} chars)")
                else:
                    print(f"  [{i+1}] EMPTY {company} - {title}")
                    mark_failed(job['id'], 'Workday API returned empty description')
                    failed += 1
            elif resp.status_code == 404:
                print(f"  [{i+1}] CLOSED {company} - {title} (404)")
                mark_closed(job['id'], 'Closed: Workday 404 not found')
                closed += 1
            else:
                print(f"  [{i+1}] FAIL {company} - {title} (HTTP {resp.status_code})")
                mark_failed(job['id'], f'Workday API HTTP {resp.status_code}')
                failed += 1
        except Exception as e:
            print(f"  [{i+1}] ERROR {company} - {title}: {e}")
            mark_failed(job['id'], str(e)[:500])
            failed += 1

        time.sleep(0.5)

    print(f"\nWorkday: {enriched} enriched, {closed} closed, {failed} failed")
    return enriched, closed, failed


# ─── Other URLs (HTTP fetch with fallback) ───────────────────────────
def enrich_other_http(jobs):
    """Try HTTP fetch for 'other' URLs before falling back to Playwright."""
    print(f"\n{'='*60}")
    print(f"OTHER (HTTP first pass): {len(jobs)} jobs")
    print(f"{'='*60}")

    enriched = 0
    closed = 0
    failed = 0
    needs_playwright = []

    for i, job in enumerate(jobs):
        url = job['canonical_url']
        title = job['title']
        company = job['company_name']

        if not url or not url.startswith('http'):
            url = f'https://{url}' if url else ''

        if not url:
            print(f"  [{i+1}] SKIP {company} - {title} (no URL)")
            mark_failed(job['id'], 'No canonical URL')
            failed += 1
            continue

        parsed = urlparse(url)
        domain = parsed.netloc.lower()

        # Sites known to need Playwright (JS rendering, anti-bot)
        playwright_domains = [
            'metacareers.com', 'careers.doordash.com', 'glassdoor.com',
            'builtinaustin.com', 'builtin.com', 'linkedin.com',
            'careers.microsoft.com', 'jobs.careers.microsoft.com',
            'atlassian.com', 'careers.salesforce.com', 'careers.procore.com',
            'wix.com', 'google.com/about/careers',
        ]

        needs_browser = any(d in domain or d in url for d in playwright_domains)

        if needs_browser:
            needs_playwright.append(job)
            continue

        # Try direct HTTP fetch
        try:
            resp = requests.get(
                url,
                headers={
                    'Accept': 'text/html,application/xhtml+xml',
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
                },
                timeout=15,
                allow_redirects=True,
            )

            if resp.status_code == 200:
                html = resp.text

                # Try JSON-LD first
                json_ld_match = re.search(
                    r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
                    html, re.DOTALL
                )
                if json_ld_match:
                    try:
                        data = json.loads(json_ld_match.group(1))
                        desc = None
                        if isinstance(data, dict):
                            desc = data.get('description') or data.get('jobDescription')
                        elif isinstance(data, list):
                            for item in data:
                                if isinstance(item, dict):
                                    desc = item.get('description') or item.get('jobDescription')
                                    if desc:
                                        break
                        if desc and len(desc) > 100:
                            save_enrichment(job['id'], desc)
                            enriched += 1
                            print(f"  [{i+1}] OK (JSON-LD) {company} - {title} ({len(desc)} chars)")
                            time.sleep(0.3)
                            continue
                    except json.JSONDecodeError:
                        pass

                # Try common description selectors via regex
                patterns = [
                    r'class="[^"]*job[_-]?description[^"]*"[^>]*>(.*?)</div>',
                    r'id="[^"]*description[^"]*"[^>]*>(.*?)</div>',
                    r'class="[^"]*posting[_-]?description[^"]*"[^>]*>(.*?)</div>',
                    r'<article[^>]*>(.*?)</article>',
                ]
                for pattern in patterns:
                    m = re.search(pattern, html, re.DOTALL | re.IGNORECASE)
                    if m and len(m.group(1)) > 200:
                        save_enrichment(job['id'], m.group(1))
                        enriched += 1
                        print(f"  [{i+1}] OK (HTML) {company} - {title} ({len(m.group(1))} chars)")
                        break
                else:
                    # Couldn't extract - needs Playwright
                    needs_playwright.append(job)
                    continue

            elif resp.status_code == 404:
                print(f"  [{i+1}] CLOSED {company} - {title} (404)")
                mark_closed(job['id'], 'Closed: HTTP 404')
                closed += 1
            elif resp.status_code == 403:
                # Anti-bot, needs Playwright
                needs_playwright.append(job)
                continue
            else:
                print(f"  [{i+1}] HTTP {resp.status_code} {company} - {title}")
                needs_playwright.append(job)
                continue

        except Exception as e:
            print(f"  [{i+1}] ERROR {company} - {title}: {e}")
            needs_playwright.append(job)
            continue

        time.sleep(0.3)

    print(f"\nOther HTTP: {enriched} enriched, {closed} closed, {failed} failed, {len(needs_playwright)} need Playwright")
    return enriched, closed, failed, needs_playwright


# ─── Main ────────────────────────────────────────────────────────────
def main():
    print("Loading pending jobs...")
    with open('pending_enrich.json') as f:
        all_jobs = json.load(f)

    print(f"Total: {len(all_jobs)} jobs")

    # Route jobs by ATS type
    greenhouse_jobs = []
    ashby_jobs = []
    lever_jobs = []
    workday_jobs = []
    other_jobs = []

    for job in all_jobs:
        url = (job.get('canonical_url') or '').lower()
        if 'greenhouse.io' in url:
            greenhouse_jobs.append(job)
        elif 'ashbyhq.com' in url:
            ashby_jobs.append(job)
        elif 'lever.co' in url:
            lever_jobs.append(job)
        elif 'workday' in url or 'myworkdayjobs' in url:
            workday_jobs.append(job)
        else:
            other_jobs.append(job)

    print(f"\nRouting: {len(greenhouse_jobs)} GH, {len(ashby_jobs)} Ashby, "
          f"{len(lever_jobs)} Lever, {len(workday_jobs)} Workday, {len(other_jobs)} Other")

    total_enriched = 0
    total_closed = 0
    total_failed = 0
    all_needs_playwright = []

    # Enrich each ATS type
    if greenhouse_jobs:
        e, c, f = enrich_greenhouse(greenhouse_jobs)
        total_enriched += e; total_closed += c; total_failed += f

    if ashby_jobs:
        e, c, f = enrich_ashby(ashby_jobs)
        total_enriched += e; total_closed += c; total_failed += f

    if lever_jobs:
        e, c, f = enrich_lever(lever_jobs)
        total_enriched += e; total_closed += c; total_failed += f

    if workday_jobs:
        e, c, f = enrich_workday(workday_jobs)
        total_enriched += e; total_closed += c; total_failed += f

    if other_jobs:
        e, c, f, needs_pw = enrich_other_http(other_jobs)
        total_enriched += e; total_closed += c; total_failed += f
        all_needs_playwright.extend(needs_pw)

    print(f"\n{'='*60}")
    print(f"SUMMARY")
    print(f"{'='*60}")
    print(f"  Enriched: {total_enriched}")
    print(f"  Closed:   {total_closed}")
    print(f"  Failed:   {total_failed}")
    print(f"  Need Playwright: {len(all_needs_playwright)}")

    if all_needs_playwright:
        print(f"\nJobs needing Playwright:")
        for job in all_needs_playwright:
            print(f"  {job['company_name']} - {job['title']}")
            print(f"    {job['canonical_url']}")

        # Save for Playwright pass
        with open('needs_playwright.json', 'w') as f:
            json.dump(all_needs_playwright, f, indent=2)
        print(f"\nSaved {len(all_needs_playwright)} jobs to needs_playwright.json")


if __name__ == '__main__':
    main()

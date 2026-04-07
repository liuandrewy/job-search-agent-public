"""Backfill full job descriptions from raw_data and ATS APIs.

Phase A: Extract descriptions from raw_jobs.raw_data (free, fast)
Phase B: Re-fetch from ATS APIs for remaining gaps

Usage:
    py -m scripts.backfill_descriptions              # Run both phases
    py -m scripts.backfill_descriptions --phase-a     # Only extract from raw_data
    py -m scripts.backfill_descriptions --phase-b     # Only re-fetch from APIs
    py -m scripts.backfill_descriptions --dry-run     # Show what would be updated
"""

import argparse
import re
import sys
import time

# Force UTF-8 output on Windows (avoids cp1252 UnicodeEncodeError for non-ASCII job descriptions)
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8', errors='replace')
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from dotenv import load_dotenv

load_dotenv()

import os  # noqa: E402
import requests  # noqa: E402
from supabase import create_client  # noqa: E402

SUPABASE_URL = os.environ.get('SUPABASE_URL')
SUPABASE_KEY = os.environ.get('SUPABASE_SERVICE_KEY')


def get_db():
    return create_client(SUPABASE_URL, SUPABASE_KEY)


def strip_html(html: str) -> str:
    """Strip HTML tags, returning plain text."""
    text = re.sub(r'<[^>]+>', ' ', html)
    return re.sub(r'\s+', ' ', text).strip()


def get_unenriched_jobs(db):
    """Fetch all jobs without description_full."""
    jobs = []
    offset = 0
    page_size = 1000
    while True:
        result = db.table('jobs').select(
            'id, canonical_url, source, company_name'
        ).is_('description_full', 'null').range(offset, offset + page_size - 1).execute()
        jobs.extend(result.data)
        if len(result.data) < page_size:
            break
        offset += page_size
    return jobs


def phase_a(db, dry_run=False):
    """Extract descriptions from raw_jobs.raw_data JSONB."""
    print("\n=== Phase A: Extract from raw_data ===")

    unenriched = get_unenriched_jobs(db)
    print(f"Found {len(unenriched)} jobs needing descriptions")

    if not unenriched:
        return 0

    # Build URL -> job_id lookup
    url_to_job = {}
    for job in unenriched:
        url_to_job[job['canonical_url']] = job['id']

    # Fetch raw_jobs with their apply_url and raw_data
    # Process in pages since there could be many
    enriched = 0
    offset = 0
    page_size = 500
    now = datetime.now(timezone.utc).isoformat()

    while True:
        result = db.table('raw_jobs').select(
            'apply_url, source, raw_data'
        ).not_.is_('raw_data', 'null').range(offset, offset + page_size - 1).execute()

        if not result.data:
            break

        for raw in result.data:
            apply_url = raw.get('apply_url', '')
            # Normalize URL to match canonical
            canonical = _normalize_url(apply_url)
            job_id = url_to_job.get(canonical)

            if not job_id:
                continue

            # Extract description based on source
            desc = _extract_description(raw)
            if not desc or len(desc) < 100:
                continue

            if dry_run:
                preview = strip_html(desc)[:80]
                print(f"  [DRY RUN] Would update job {job_id}: {preview}...")
            else:
                db.table('jobs').update({
                    'description_full': desc,
                    'enriched_at': now,
                }).eq('id', job_id).execute()

            enriched += 1
            # Remove from lookup so we don't process again
            del url_to_job[canonical]

        offset += page_size
        if len(result.data) < page_size:
            break

    print(f"Phase A: enriched {enriched} jobs from raw_data")
    return enriched


def _normalize_url(url: str) -> str:
    """Simple URL normalization matching the pipeline's canonical URL logic."""
    if not url:
        return ''
    # Remove tracking params and fragments
    url = re.sub(r'[?#].*$', '', url)
    # Remove trailing slash
    url = url.rstrip('/')
    # Lowercase the domain portion
    match = re.match(r'(https?://[^/]+)(.*)', url)
    if match:
        url = match.group(1).lower() + match.group(2)
    return url


def _extract_description(raw: dict) -> str:
    """Extract full HTML description from raw_data based on source."""
    source = raw.get('source', '')
    rd = raw.get('raw_data', {}) or {}

    if source == 'greenhouse_api':
        return rd.get('content', '')

    elif source == 'lever_api':
        # Lever stores description + additional sections in 'lists'
        parts = []
        desc = rd.get('description', '')
        if desc:
            parts.append(desc)
        for lst in rd.get('lists', []):
            text = lst.get('text', '')
            content = lst.get('content', '')
            if text:
                parts.append(f'<h3>{text}</h3>')
            if content:
                parts.append(content)
        return '\n'.join(parts)

    elif source == 'ashby_api':
        # Ashby list API doesn't include description in raw_data
        return ''

    elif source == 'builtin':
        return rd.get('description', '')

    return ''


def phase_b(db, dry_run=False):
    """Re-fetch descriptions from ATS APIs for remaining gaps."""
    print("\n=== Phase B: Re-fetch from ATS APIs ===")

    unenriched = get_unenriched_jobs(db)
    print(f"Found {len(unenriched)} jobs still needing descriptions")

    if not unenriched:
        return 0

    # Route each job to the right fetcher based on URL pattern (not source column)
    # This handles discovery_sprint, builtin, etc. that point to real ATS boards
    gh_jobs, lever_jobs, ashby_jobs, wd_jobs, unknown_jobs = [], [], [], [], []
    for job in unenriched:
        url = job['canonical_url']
        if 'greenhouse.io' in url:
            gh_jobs.append(job)
        elif 'lever.co' in url:
            lever_jobs.append(job)
        elif 'ashbyhq.com' in url:
            ashby_jobs.append(job)
        elif 'myworkdayjobs.com' in url:
            wd_jobs.append(job)
        else:
            unknown_jobs.append(job)

    print(f"  Greenhouse: {len(gh_jobs)}, Lever: {len(lever_jobs)}, "
          f"Ashby: {len(ashby_jobs)}, Workday: {len(wd_jobs)}, Other: {len(unknown_jobs)}")

    now = datetime.now(timezone.utc).isoformat()
    results = []  # list of (job_id, company_name, description)

    # Ashby: fetch each board once, resolve all jobs from cache
    if ashby_jobs:
        print(f"\nFetching {len(ashby_jobs)} Ashby descriptions (board-level caching)...")
        results.extend(_enrich_ashby_batch(ashby_jobs))

    # All other ATS: parallel HTTP fetches
    for label, jobs, fetch_fn in [
        ('Greenhouse', gh_jobs, _fetch_greenhouse_description),
        ('Lever', lever_jobs, _fetch_lever_description),
        ('Workday', wd_jobs, _fetch_workday_description),
        ('Generic HTML', unknown_jobs, _fetch_generic_description),
    ]:
        if not jobs:
            continue
        print(f"\nFetching {len(jobs)} {label} descriptions (parallel)...")
        results.extend(_parallel_fetch(jobs, fetch_fn))

    # Write results to DB
    enriched = 0
    for job_id, company_name, desc in results:
        if dry_run:
            print(f"  [DRY RUN] {company_name}: {strip_html(desc)[:60]}...")
        else:
            db.table('jobs').update({
                'description_full': desc,
                'enriched_at': now,
            }).eq('id', job_id).execute()
        enriched += 1

    print(f"\nPhase B: enriched {enriched} jobs from APIs")
    return enriched


def _parallel_fetch(jobs, fetch_fn, max_workers=10):
    """Fetch descriptions in parallel. Returns list of (job_id, company_name, desc)."""
    results = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_to_job = {
            executor.submit(fetch_fn, job['canonical_url']): job
            for job in jobs
        }
        for future in as_completed(future_to_job):
            job = future_to_job[future]
            try:
                desc = future.result()
                if desc and len(desc) > 100:
                    results.append((job['id'], job['company_name'], desc))
            except Exception as e:
                print(f"  Error fetching {job['company_name']}: {e}")
    return results


def _enrich_ashby_batch(jobs):
    """Fetch Ashby descriptions with board-level caching (one API call per company)."""
    by_token = {}
    for job in jobs:
        match = re.search(r'jobs\.ashbyhq\.com/([^/]+)/([a-f0-9-]+)', job['canonical_url'])
        if match:
            token, job_id = match.group(1), match.group(2)
            by_token.setdefault(token, []).append((job, job_id))

    results = []
    # Fetch each board in parallel (one request per company, not per job)
    with ThreadPoolExecutor(max_workers=10) as executor:
        future_to_token = {
            executor.submit(_fetch_ashby_board, token): token
            for token in by_token
        }
        for future in as_completed(future_to_token):
            token = future_to_token[future]
            try:
                board = future.result()
            except Exception as e:
                print(f"  Error fetching Ashby board {token}: {e}")
                continue
            for job, job_id in by_token[token]:
                desc = board.get(job_id, '')
                if desc and len(desc) > 100:
                    results.append((job['id'], job['company_name'], desc))
    return results


def _fetch_greenhouse_description(canonical_url: str) -> str:
    """Fetch full description for a Greenhouse job by URL."""
    # Pattern 1: boards.greenhouse.io/{token}/jobs/{id}
    # Pattern 2: job-boards.greenhouse.io/{token}/jobs/{id}
    match = re.search(r'(?:job-)?boards\.greenhouse\.io/([^/]+)/jobs/(\d+)', canonical_url)
    if match:
        token, job_id = match.group(1), match.group(2)
        return _gh_api_fetch(token, job_id)

    # Pattern 3: greenhouse.io/embed/job_app?for={token}&token={id}
    match = re.search(r'greenhouse\.io/embed/job_app\?for=(\w+)&token=(\d+)', canonical_url)
    if match:
        token, job_id = match.group(1), match.group(2)
        return _gh_api_fetch(token, job_id)

    return ''


def _gh_api_fetch(token: str, job_id: str) -> str:
    """Fetch a single Greenhouse job description via API."""
    try:
        resp = requests.get(
            f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job_id}',
            params={'content': 'true'},
            timeout=10
        )
        if resp.status_code == 200:
            return resp.json().get('content', '')
    except Exception as e:
        print(f"  Greenhouse API error for {token}/{job_id}: {e}")
    return ''


def _fetch_lever_description(canonical_url: str) -> str:
    """Fetch full description for a Lever job by URL."""
    # Extract token and job ID from URL like:
    # https://jobs.lever.co/stripe/abc-def-123
    match = re.search(r'jobs\.lever\.co/([^/]+)/([a-f0-9-]+)', canonical_url)
    if not match:
        return ''
    token, job_id = match.group(1), match.group(2)
    try:
        resp = requests.get(
            f'https://api.lever.co/v0/postings/{token}/{job_id}',
            timeout=10
        )
        if resp.status_code == 200:
            data = resp.json()
            parts = [data.get('description', '')]
            for lst in data.get('lists', []):
                text = lst.get('text', '')
                content = lst.get('content', '')
                if text:
                    parts.append(f'<h3>{text}</h3>')
                if content:
                    parts.append(content)
            return '\n'.join(parts)
    except Exception as e:
        print(f"  Lever API error for {token}/{job_id}: {e}")
    return ''


def _fetch_ashby_board(token: str) -> dict:
    """Fetch all job descriptions from an Ashby board. Returns {job_id: descriptionHtml}."""
    # Try GraphQL first (includes descriptionHtml for all jobs in one call)
    try:
        resp = requests.post(
            'https://jobs.ashbyhq.com/api/non-user-graphql',
            json={
                'operationName': 'ApiJobBoardWithTeams',
                'variables': {'organizationHostedJobsPageName': token},
                'query': '''query ApiJobBoardWithTeams($organizationHostedJobsPageName: String!) {
                    jobBoard: jobBoardWithTeams(organizationHostedJobsPageName: $organizationHostedJobsPageName) {
                        jobs { id title descriptionHtml }
                    }
                }'''
            },
            timeout=10
        )
        if resp.status_code == 200:
            data = resp.json()
            jobs = data.get('data', {}).get('jobBoard', {}).get('jobs', [])
            if jobs:
                return {job['id']: job.get('descriptionHtml', '') for job in jobs}
    except Exception as e:
        print(f"  Ashby GraphQL error for {token}: {e}")

    # Fallback: posting API (index by URL slug)
    try:
        resp = requests.get(
            f'https://api.ashbyhq.com/posting-api/job-board/{token}',
            timeout=10
        )
        if resp.status_code == 200:
            data = resp.json()
            result = {}
            for job in data.get('jobs', []):
                url_match = re.search(r'/([a-f0-9-]+)$', job.get('jobUrl', ''))
                if url_match:
                    result[url_match.group(1)] = job.get('descriptionHtml') or job.get('description', '')
            return result
    except Exception as e:
        print(f"  Ashby posting API error for {token}: {e}")

    return {}


def _fetch_workday_description(canonical_url: str) -> str:
    """Fetch full description for a Workday job by URL."""
    # URL like: https://disney.wd5.myworkdayjobs.com/en-US/disneycareer/job/...
    match = re.match(
        r'https?://([^.]+)\.wd(\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([^/]+)(/job/.+)',
        canonical_url
    )
    if not match:
        return ''

    company = match.group(1)
    wd_num = match.group(2)
    site = match.group(3)
    job_path = match.group(4)

    detail_url = f'https://{company}.wd{wd_num}.myworkdayjobs.com/wday/cxs/{company}/{site}{job_path}'
    try:
        resp = requests.get(
            detail_url,
            headers={'Accept': 'application/json'},
            timeout=15
        )
        if resp.status_code == 200:
            return resp.json().get('jobPostingInfo', {}).get('jobDescription', '')
    except Exception as e:
        print(f"  Workday API error for {canonical_url[:60]}: {e}")
    return ''


def _fetch_generic_description(canonical_url: str) -> str:
    """Fetch job description from any careers page by scraping the HTML.

    Uses common job description selectors and falls back to extracting
    the largest text block on the page.
    """
    try:
        resp = requests.get(
            canonical_url,
            headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                              '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
                'Accept': 'text/html,application/xhtml+xml',
            },
            timeout=15,
            allow_redirects=True,
        )
        if resp.status_code != 200:
            return ''

        from bs4 import BeautifulSoup
        soup = BeautifulSoup(resp.text, 'html.parser')

        # Remove script/style/nav/header/footer noise
        for tag in soup.find_all(['script', 'style', 'nav', 'header', 'footer', 'noscript']):
            tag.decompose()

        # Try common job description selectors (ordered by specificity)
        selectors = [
            '[data-automation="jobDescription"]',   # Some custom ATS
            '.job-description',
            '.jobDescription',
            '#job-description',
            '#jobDescription',
            '[class*="job-description"]',
            '[class*="jobDescription"]',
            '[class*="description"]',
            'article',
            '[role="main"]',
            'main',
        ]

        for selector in selectors:
            elem = soup.select_one(selector)
            if elem:
                text = elem.get_text(separator=' ', strip=True)
                if len(text) > 200:  # Must be substantial
                    return text[:50000]

        # Fallback: find the largest text block in the body
        body = soup.find('body')
        if body:
            # Get all divs/sections and pick the one with the most text
            best_text = ''
            for container in body.find_all(['div', 'section']):
                text = container.get_text(separator=' ', strip=True)
                if len(text) > len(best_text) and len(text) > 300:
                    best_text = text

            if best_text:
                return best_text[:50000]

    except ImportError:
        print("  Warning: beautifulsoup4 not installed, skipping generic HTML fetch")
    except Exception as e:
        print(f"  Error fetching {canonical_url[:60]}: {e}")
    return ''


def phase_c(db, dry_run=False):
    """Re-generate snippets for Greenhouse/Lever jobs to fix HTML entity encoding.

    Uses the updated strip_html (with html.unescape) to produce clean snippets
    from description_full. This is a one-time migration — the pipeline will
    produce correct snippets going forward after the strip_html fix.
    """
    import html as html_module

    print("\n=== Phase C: Fix Greenhouse/Lever snippet encoding ===")

    # Fetch jobs with description_full from these sources
    jobs = []
    offset = 0
    page_size = 1000
    while True:
        result = db.table('jobs').select(
            'id, description_full, source'
        ).in_('source', ['greenhouse_api', 'lever_api']).not_.is_(
            'description_full', 'null'
        ).range(offset, offset + page_size - 1).execute()
        jobs.extend(result.data)
        if len(result.data) < page_size:
            break
        offset += page_size

    print(f"Found {len(jobs)} Greenhouse/Lever jobs with description_full")

    if not jobs:
        return 0

    updated = 0
    for job in jobs:
        desc = job.get('description_full', '')
        if not desc:
            continue

        # Generate new snippet with entity decoding
        new_snippet = strip_html_with_unescape(desc)[:500]

        if dry_run:
            print(f"  [DRY RUN] {job['id']} ({job['source']}): {new_snippet[:60]}...")
        else:
            db.table('jobs').update({
                'description_snippet': new_snippet,
            }).eq('id', job['id']).execute()

        updated += 1

    print(f"Phase C: updated {updated} snippets")
    return updated


def strip_html_with_unescape(html_str: str) -> str:
    """Strip HTML tags and decode entities — mirrors the pipeline's updated strip_html."""
    import html as html_module
    text = re.sub(r'<[^>]+>', ' ', html_str)
    text = html_module.unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


def main():
    parser = argparse.ArgumentParser(description='Backfill full job descriptions')
    parser.add_argument('--phase-a', action='store_true', help='Only run Phase A (raw_data extraction)')
    parser.add_argument('--phase-b', action='store_true', help='Only run Phase B (API re-fetch)')
    parser.add_argument('--phase-c', action='store_true', help='Only run Phase C (fix snippet encoding)')
    parser.add_argument('--dry-run', action='store_true', help='Show what would be updated without writing')
    args = parser.parse_args()

    if not SUPABASE_URL or not SUPABASE_KEY:
        print("Error: SUPABASE_URL and SUPABASE_SERVICE_KEY must be set")
        sys.exit(1)

    db = get_db()

    # If a specific phase is requested, only run that one
    specific_phase = args.phase_a or args.phase_b or args.phase_c

    run_a = args.phase_a or not specific_phase
    run_b = args.phase_b or not specific_phase
    run_c = args.phase_c or not specific_phase

    total = 0
    if run_a:
        total += phase_a(db, dry_run=args.dry_run)
    if run_b:
        total += phase_b(db, dry_run=args.dry_run)
    if run_c:
        total += phase_c(db, dry_run=args.dry_run)

    print(f"\n{'[DRY RUN] ' if args.dry_run else ''}Total enriched: {total} jobs")
    print("\nJobs with fit_category=NULL will be scored on the next pipeline run.")


if __name__ == '__main__':
    main()

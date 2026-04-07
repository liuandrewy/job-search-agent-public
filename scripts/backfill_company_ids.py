"""Backfill company_id on jobs table using canonical_url token extraction.

Extracts ATS tokens from canonical_url and matches against companies.ats_token.
Safe to run multiple times (idempotent — only updates NULL company_id rows).

Usage: python scripts/backfill_company_ids.py [--dry-run]
"""
import re
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.storage.supabase_client import SupabaseClient


def extract_token_from_url(url: str) -> str | None:
    """Extract the ATS company token from a canonical job URL."""
    if not url:
        return None

    # Greenhouse: https://boards.greenhouse.io/{token}/jobs/...
    if 'greenhouse.io' in url:
        m = re.search(r'greenhouse\.io/([^/]+)', url)
        return m.group(1) if m else None

    # Lever: https://jobs.lever.co/{token}/...
    if 'lever.co' in url:
        m = re.search(r'lever\.co/([^/]+)', url)
        return m.group(1) if m else None

    # Ashby: https://jobs.ashbyhq.com/{token}/...
    if 'ashbyhq.com' in url:
        m = re.search(r'ashbyhq\.com/([^/]+)', url)
        return m.group(1) if m else None

    # SmartRecruiters: https://careers.smartrecruiters.com/{token}/...
    if 'smartrecruiters.com' in url:
        m = re.search(r'smartrecruiters\.com/([^/]+)', url)
        return m.group(1) if m else None

    # Workday: https://{company}.wd{N}.myworkdayjobs.com/{site}/...
    # ats_token in DB is the full tenant URL, so reconstruct base
    if 'myworkdayjobs.com' in url:
        m = re.match(r'(https?://[^/]+\.myworkdayjobs\.com/[^/]+)', url)
        return m.group(1) if m else None

    return None


def backfill_company_ids():
    dry_run = '--dry-run' in sys.argv
    db = SupabaseClient()

    # Load all companies into lookup dicts
    print("Loading companies...")
    all_companies = []
    offset = 0
    while True:
        page = (db.client.table('companies')
            .select('id, name, ats_token')
            .range(offset, offset + 999)
            .execute())
        all_companies.extend(page.data)
        if len(page.data) < 1000:
            break
        offset += 1000

    by_token = {}
    by_name = {}
    for c in all_companies:
        if c.get('ats_token'):
            by_token[c['ats_token']] = c['id']
        if c.get('name'):
            by_name[c['name'].lower()] = c['id']
    print(f"Loaded {len(all_companies)} companies ({len(by_token)} tokens, {len(by_name)} names)")

    # Fetch jobs with NULL company_id (paginated)
    print("Loading jobs with NULL company_id...")
    jobs = []
    offset = 0
    while True:
        page = (db.client.table('jobs')
            .select('id, canonical_url, source, company_name')
            .is_('company_id', 'null')
            .range(offset, offset + 999)
            .execute())
        jobs.extend(page.data)
        if len(page.data) < 1000:
            break
        offset += 1000

    print(f"Found {len(jobs)} jobs with NULL company_id")

    # Match and collect updates
    matched = 0
    unmatched_by_source = {}

    for job in jobs:
        company_id = None

        # Priority 1: Extract token from URL and match
        token = extract_token_from_url(job.get('canonical_url', ''))
        if token:
            company_id = by_token.get(token)

        # Priority 2: Case-insensitive name match
        if not company_id and job.get('company_name'):
            company_id = by_name.get(job['company_name'].lower())

        if company_id:
            matched += 1
            if not dry_run:
                db.client.table('jobs').update({
                    'company_id': company_id
                }).eq('id', job['id']).execute()
        else:
            src = job.get('source', 'unknown')
            unmatched_by_source[src] = unmatched_by_source.get(src, 0) + 1

    mode = "DRY RUN" if dry_run else "APPLIED"
    unmatched = len(jobs) - matched
    print(f"\n[{mode}] Results:")
    print(f"  Matched: {matched}/{len(jobs)} jobs")
    print(f"  Unmatched: {unmatched}")
    if unmatched_by_source:
        print(f"  Unmatched by source:")
        for src, count in sorted(unmatched_by_source.items(), key=lambda x: -x[1]):
            print(f"    {src}: {count}")


if __name__ == '__main__':
    backfill_company_ids()

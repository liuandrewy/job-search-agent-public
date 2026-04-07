#!/usr/bin/env python3
"""Enrich Ashby jobs missing descriptions via the Posting API.

Fetches each company's board listing (which includes full descriptionHtml),
matches jobs by Ashby job ID extracted from canonical_url, and updates
description_full in the jobs table.

Usage:
    py scripts/enrich_ashby_descriptions.py [--dry-run] [--limit N]
"""

import argparse
import os
import re
import sys
import time
from collections import defaultdict

import dotenv
import requests

dotenv.load_dotenv()

from supabase import create_client

POSTING_API_URL = 'https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true'


def _flush_updates(sb, updates_batch):
    """Update jobs one at a time (upsert fails due to NOT NULL constraints)."""
    for record in updates_batch:
        job_id = record.pop('id')
        sb.table('jobs').update(record).eq('id', job_id).execute()
    print(f"  -> flushed {len(updates_batch)} updates")


def get_supabase():
    return create_client(os.environ['SUPABASE_URL'], os.environ['SUPABASE_SERVICE_KEY'])


def parse_ashby_url(canonical_url: str):
    """Extract (slug, job_id) from an Ashby canonical URL."""
    m = re.match(r'https://jobs\.ashbyhq\.com/([^/]+)/([0-9a-f-]+)', canonical_url or '')
    if m:
        return m.group(1), m.group(2)
    return None, None


def fetch_board_jobs(slug: str) -> dict:
    """Fetch all jobs from an Ashby board. Returns {job_id: job_dict}."""
    url = POSTING_API_URL.format(slug=slug)
    try:
        r = requests.get(url, timeout=30)
        if r.status_code == 404:
            return {}
        r.raise_for_status()
        data = r.json()
        return {j['id']: j for j in data.get('jobs', [])}
    except Exception as e:
        print(f"  ERROR fetching {slug}: {e}")
        return {}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true', help='Print what would be updated without writing')
    parser.add_argument('--limit', type=int, default=0, help='Max jobs to enrich (0=all)')
    args = parser.parse_args()

    sb = get_supabase()

    # Fetch all Ashby triage-PASS jobs missing descriptions
    # Paginate to avoid 1000-row limit
    all_jobs = []
    page_size = 1000
    offset = 0
    while True:
        r = (sb.table('jobs')
             .select('id, title, company_name, canonical_url, description_full, resume_fit_score')
             .eq('source', 'ashby_api')
             .gte('resume_fit_score', 6)
             .is_('duplicate_of', 'null')
             .range(offset, offset + page_size - 1)
             .execute())
        all_jobs.extend(r.data)
        if len(r.data) < page_size:
            break
        offset += page_size

    # Filter to those missing descriptions
    needs_enrichment = [
        j for j in all_jobs
        if not j.get('description_full') or len(j.get('description_full', '') or '') < 50
    ]

    if args.limit > 0:
        needs_enrichment = needs_enrichment[:args.limit]

    print(f"Total Ashby triage-PASS: {len(all_jobs)}")
    print(f"Needing enrichment: {len(needs_enrichment)}")

    if not needs_enrichment:
        print("Nothing to enrich.")
        return

    # Group by slug
    by_slug = defaultdict(list)
    no_slug = []
    for j in needs_enrichment:
        slug, job_id = parse_ashby_url(j['canonical_url'])
        if slug and job_id:
            j['_ashby_job_id'] = job_id
            by_slug[slug].append(j)
        else:
            no_slug.append(j)

    print(f"Unique company slugs: {len(by_slug)}")
    if no_slug:
        print(f"Jobs with unparseable URLs (skipped): {len(no_slug)}")
    print()

    enriched = 0
    not_found = 0
    no_desc_in_api = 0
    api_errors = 0
    updates_batch = []

    for i, (slug, jobs) in enumerate(sorted(by_slug.items()), 1):
        print(f"[{i}/{len(by_slug)}] {slug} ({len(jobs)} jobs)...", end=" ", flush=True)

        board_jobs = fetch_board_jobs(slug)
        if not board_jobs:
            print(f"empty/error")
            api_errors += len(jobs)
            continue

        found = 0
        for j in jobs:
            ashby_id = j['_ashby_job_id']
            api_job = board_jobs.get(ashby_id)

            if not api_job:
                not_found += 1
                continue

            desc_html = api_job.get('descriptionHtml', '')
            desc_plain = api_job.get('descriptionPlain', '')
            description = desc_html or desc_plain

            if not description or len(description) < 50:
                no_desc_in_api += 1
                continue

            if not args.dry_run:
                updates_batch.append({
                    'id': j['id'],
                    'description_full': description,
                    'enriched_at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                    'enrichment_failure_reason': None,
                })

            enriched += 1
            found += 1

        print(f"{found}/{len(jobs)} enriched ({len(board_jobs)} on board)")

        # Flush updates every 50
        if not args.dry_run and len(updates_batch) >= 50:
            _flush_updates(sb, updates_batch)
            updates_batch = []

        # Rate limit: 0.3s between API calls
        time.sleep(0.3)

    # Final flush
    if not args.dry_run and updates_batch:
        _flush_updates(sb, updates_batch)

    print()
    print(f"=== Results ===")
    print(f"Enriched:        {enriched}")
    print(f"Not on board:    {not_found} (job removed/closed)")
    print(f"No desc in API:  {no_desc_in_api}")
    print(f"API errors:      {api_errors}")
    if args.dry_run:
        print("(dry run — no DB writes)")


if __name__ == '__main__':
    main()

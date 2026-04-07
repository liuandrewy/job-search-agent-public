#!/usr/bin/env python3
"""Ingest custom ATS job leads from a discovery sprint JSON file into the jobs table.

Handles two formats:
- v3 leads format: {"leads": [{"company": ..., "title": ..., "url": ...}]}
- Regional format: {"companies": [{"name": ..., "ats_provider": "custom", "matching_jobs": [...]}]}

For regional format, only processes companies with custom/unknown ATS providers.
Supported ATS companies are handled by ingest_sprint_companies.py instead.

Usage:
    python scripts/ingest_sprint_jobs.py reports/sprint_custom_ats_leads_2026-03-29.json
    python scripts/ingest_sprint_jobs.py reports/sprint_custom_ats_leads_2026-03-29.json --dry-run
    python scripts/ingest_sprint_jobs.py reports/discovery_sprint_2026-03-29_austin.json  # regional format
"""

import argparse
import json
import sys
import os

# Allow imports from project root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.processing.filters import compute_title_filter_pass
from src.storage.supabase_client import SupabaseClient


SUPPORTED_ATS = {'greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters'}


def load_file(path: str) -> dict:
    """Load and validate the sprint JSON file."""
    if not os.path.exists(path):
        print(f"ERROR: File not found: {path}")
        sys.exit(1)

    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    if 'leads' not in data and 'companies' not in data:
        print("ERROR: JSON file must have 'leads' or 'companies' key.")
        sys.exit(1)

    return data


def extract_jobs(data: dict) -> list:
    """Extract job records from either v3 leads format or regional companies format."""
    jobs = []

    # v3 format: {"leads": [...]}
    if 'leads' in data:
        for lead in data['leads']:
            url = lead.get('url')
            if not url:
                continue
            title = lead['title']
            jobs.append({
                'canonical_url': url,
                'title': title,
                'company_name': lead['company'],
                'location': lead.get('location'),
                'location_bucket': lead.get('location_bucket'),
                'source': 'discovery_sprint',
                'is_remote': lead.get('location_bucket') == 'remote',
                'passes_title_filter': compute_title_filter_pass(title),
            })

    # Regional format: {"companies": [...]} — only custom/unknown ATS
    elif 'companies' in data:
        for company in data['companies']:
            provider = (company.get('ats_provider') or '').lower().strip()
            # Skip supported ATS companies (handled by ingest_sprint_companies.py)
            if provider in SUPPORTED_ATS:
                continue
            for job in company.get('matching_jobs', []):
                url = job.get('url')
                if not url:
                    continue
                title = job['title']
                jobs.append({
                    'canonical_url': url,
                    'title': title,
                    'company_name': company['name'],
                    'location': job.get('location'),
                    'location_bucket': job.get('location_bucket'),
                    'source': 'discovery_sprint',
                    'is_remote': job.get('location_bucket') == 'remote',
                    'passes_title_filter': compute_title_filter_pass(title),
                })

    return jobs


def get_existing_urls(client: SupabaseClient, urls: list) -> set:
    """Check which canonical_urls already exist in the jobs table."""
    existing = set()
    batch_size = 100
    for i in range(0, len(urls), batch_size):
        batch = urls[i:i + batch_size]
        result = client.client.table('jobs').select(
            'canonical_url'
        ).in_('canonical_url', batch).execute()
        for row in result.data:
            existing.add(row['canonical_url'])
    return existing


def main():
    parser = argparse.ArgumentParser(
        description='Ingest custom ATS job leads from sprint JSON into jobs table'
    )
    parser.add_argument(
        'file',
        help='Path to sprint JSON file (v3 leads or regional format)'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Print what would be inserted without actually inserting'
    )
    args = parser.parse_args()

    # Load sprint data
    data = load_file(args.file)
    jobs = extract_jobs(data)
    sprint_id = data.get('sprint_id', 'unknown')
    print(f"Sprint: {sprint_id}")
    print(f"Custom ATS jobs extracted: {len(jobs)}")
    print()

    if not jobs:
        print("No custom ATS jobs to process.")
        return

    # Connect to Supabase and check for existing URLs
    client = SupabaseClient()
    urls = [j['canonical_url'] for j in jobs]
    existing_urls = get_existing_urls(client, urls)
    print(f"Already in DB: {len(existing_urls)}")
    print()

    # Process each job
    added = 0
    already_existed = 0
    errors = 0

    for job in jobs:
        url = job['canonical_url']

        if url in existing_urls:
            print(f"  EXISTS: {job['company_name']} — {job['title']}")
            already_existed += 1
            continue

        if args.dry_run:
            print(f"  WOULD ADD: {job['company_name']} — {job['title']}")
            added += 1
        else:
            try:
                client.upsert_job(job)
                print(f"  ADDED: {job['company_name']} — {job['title']}")
                added += 1
                existing_urls.add(url)
            except Exception as e:
                print(f"  ERROR: {job['company_name']} — {job['title']}: {e}")
                errors += 1

    # Summary
    print()
    print("=" * 50)
    print(f"{'DRY RUN ' if args.dry_run else ''}SUMMARY")
    print("=" * 50)
    print(f"  Added:            {added}")
    print(f"  Already existed:  {already_existed}")
    if errors:
        print(f"  Errors:           {errors}")
    print(f"  Total processed:  {len(jobs)}")

    if args.dry_run:
        print()
        print(f"This was a dry run. No changes were made to the database.")
        print(f"Run without --dry-run to insert {added} jobs.")


if __name__ == '__main__':
    main()

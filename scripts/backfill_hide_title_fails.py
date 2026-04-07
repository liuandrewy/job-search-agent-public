"""Backfill: mark jobs that fail the title filter as is_hidden=True.

Usage:
    py scripts/backfill_hide_title_fails.py --dry-run   # preview only
    py scripts/backfill_hide_title_fails.py              # execute
"""
import argparse
import sys
import os

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.storage.supabase_client import SupabaseClient
from src.processing.filters import compute_title_filter_pass


def main():
    parser = argparse.ArgumentParser(description="Hide jobs that fail title filter")
    parser.add_argument('--dry-run', action='store_true', help="Preview without updating")
    args = parser.parse_args()

    client = SupabaseClient()

    # Fetch all non-hidden, non-applied jobs (paginate to get all)
    all_jobs = []
    page_size = 1000
    offset = 0

    while True:
        result = (
            client.client.table('jobs')
            .select('id, title, company_name, is_applied, application_id, duplicate_of')
            .eq('is_hidden', False)
            .is_('duplicate_of', 'null')
            .range(offset, offset + page_size - 1)
            .execute()
        )
        batch = result.data
        all_jobs.extend(batch)
        if len(batch) < page_size:
            break
        offset += page_size

    print(f"Fetched {len(all_jobs)} non-hidden, non-duplicate jobs")

    # Evaluate title filter
    to_hide = []
    for job in all_jobs:
        title = job.get('title', '')
        if not compute_title_filter_pass(title):
            # Don't hide applied/tracked jobs
            if job.get('is_applied') or job.get('application_id'):
                continue
            to_hide.append(job)

    print(f"\nTitle filter failures: {len(to_hide)} jobs to hide")

    if not to_hide:
        print("Nothing to do.")
        return

    # Show sample
    print(f"\nSample titles being hidden (first 30):")
    for job in to_hide[:30]:
        print(f"  - {job['title']}  ({job['company_name']})")

    if len(to_hide) > 30:
        print(f"  ... and {len(to_hide) - 30} more")

    if args.dry_run:
        print("\n[DRY RUN] No changes made.")
        return

    # Batch update in chunks of 100
    hidden_count = 0
    ids = [j['id'] for j in to_hide]
    chunk_size = 100

    for i in range(0, len(ids), chunk_size):
        chunk = ids[i:i + chunk_size]
        result = (
            client.client.table('jobs')
            .update({'is_hidden': True})
            .in_('id', chunk)
            .execute()
        )
        hidden_count += len(result.data)

    print(f"\nHidden {hidden_count} jobs.")


if __name__ == '__main__':
    main()

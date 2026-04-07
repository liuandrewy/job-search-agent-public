"""Backfill passes_title_filter for all existing jobs.

Loads all jobs from DB with pagination, evaluates each title with
compute_title_filter_pass(), and batch-updates the column.

Usage:
    python scripts/backfill_title_filter.py [--dry-run]
"""

import argparse
import sys
import os

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.storage.supabase_client import SupabaseClient
from src.processing.filters import compute_title_filter_pass


def backfill(dry_run: bool = False):
    db = SupabaseClient()
    page_size = 1000
    offset = 0
    total = 0
    true_count = 0
    false_count = 0

    print("Loading all jobs from database...")

    # Collect updates: {id: passes_title_filter}
    updates_true = []
    updates_false = []

    while True:
        result = (db.client.table('jobs')
            .select('id, title')
            .range(offset, offset + page_size - 1)
            .execute())

        if not result.data:
            break

        for job in result.data:
            passes = compute_title_filter_pass(job.get('title', ''))
            if passes:
                updates_true.append(job['id'])
                true_count += 1
            else:
                updates_false.append(job['id'])
                false_count += 1
            total += 1

        print(f"  Scanned {total} jobs (offset {offset})...")

        if len(result.data) < page_size:
            break
        offset += page_size

    print(f"\nResults: {total} jobs total")
    print(f"  passes_title_filter=true:  {true_count}")
    print(f"  passes_title_filter=false: {false_count}")

    if dry_run:
        print("\n[DRY RUN] No changes written.")
        return

    # Batch update in chunks of 100
    batch_size = 100
    written = 0

    print(f"\nWriting updates...")

    # Update true values
    for i in range(0, len(updates_true), batch_size):
        batch = updates_true[i:i + batch_size]
        db.client.table('jobs').update(
            {'passes_title_filter': True}
        ).in_('id', batch).execute()
        written += len(batch)
        if (i // batch_size + 1) % 5 == 0:
            print(f"  Updated {written}/{total} jobs...")

    # Update false values
    for i in range(0, len(updates_false), batch_size):
        batch = updates_false[i:i + batch_size]
        db.client.table('jobs').update(
            {'passes_title_filter': False}
        ).in_('id', batch).execute()
        written += len(batch)
        if (i // batch_size + 1) % 5 == 0:
            print(f"  Updated {written}/{total} jobs...")

    print(f"\nDone! Updated {written} jobs.")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Backfill passes_title_filter column')
    parser.add_argument('--dry-run', action='store_true', help='Scan only, no writes')
    args = parser.parse_args()
    backfill(dry_run=args.dry_run)

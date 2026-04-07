#!/usr/bin/env python3
"""Backfill filter fixes for title and location false positives.

This script identifies and fixes existing false positives in the database:
1. Title false positives (context-aware exclusions)
2. Location false positives (empty location defaulting to remote)

Usage:
    python scripts/backfill_filter_fixes.py --dry-run
    python scripts/backfill_filter_fixes.py --title
    python scripts/backfill_filter_fixes.py --location
    python scripts/backfill_filter_fixes.py  # Run both
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from src.storage.supabase_client import SupabaseClient
from src.processing.filters import has_context_exclusion, compute_title_filter_pass, assign_location_bucket_multi, NON_US_INDICATORS
from src.processing.data_cleanup import extract_locations


def backfill_title_fixes(dry_run=False):
    """Re-evaluate title filter for suspected false positives.

    Returns the number of jobs that would be/were updated.
    """
    db = SupabaseClient()

    # Fetch jobs with passes_title_filter = true
    print("Fetching jobs with passes_title_filter = true...")
    result = db.client.table('jobs').select(
        'id, title'
    ).eq('passes_title_filter', True).execute()

    print(f"  Found {len(result.data)} jobs to check")

    updates_to_false = []
    for job in result.data:
        if has_context_exclusion(job['title']):
            updates_to_false.append(job['id'])
            if dry_run:
                print(f"  [WOULD UPDATE] {job['title']}")
            else:
                print(f"  [UPDATING] {job['title']}")

    print(f"\nFound {len(updates_to_false)} title false positives")

    if not dry_run and updates_to_false:
        # Batch update passes_title_filter = false
        for i in range(0, len(updates_to_false), 100):
            batch = updates_to_false[i:i+100]
            db.client.table('jobs').update({
                'passes_title_filter': False
            }).in_('id', batch).execute()
            print(f"  ... updated {min(i+100, len(updates_to_false))}/{len(updates_to_false)} jobs")

    return len(updates_to_false)


def backfill_location_fixes(dry_run=False):
    """Re-evaluate location bucket for empty locations.

    Returns the number of jobs that would be/were updated.
    """
    db = SupabaseClient()

    # Fetch jobs with empty location in remote bucket
    print("Fetching jobs with empty/null location in remote bucket...")

    # Fallback: fetch all remote and filter in Python
    result = db.client.table('jobs').select(
        'id, title, company_name, location, location_normalized'
    ).eq('location_bucket', 'remote').execute()

    data = [j for j in result.data if not j.get('location')]

    print(f"  Found {len(data)} jobs to check")

    updates_to_null = []
    for job in data:
        # If both location fields are empty, it's a false positive
        if not job.get('location') and not job.get('location_normalized'):
            updates_to_null.append(job['id'])
            if dry_run:
                print(f"  [WOULD UPDATE] {job.get('company_name', 'N/A')} - {job.get('title', 'N/A')}")
            else:
                print(f"  [UPDATING] {job.get('company_name', 'N/A')} - {job.get('title', 'N/A')}")

    print(f"\nFound {len(updates_to_null)} location false positives")

    if not dry_run and updates_to_null:
        # Batch update location_bucket = NULL
        for i in range(0, len(updates_to_null), 100):
            batch = updates_to_null[i:i+100]
            db.client.table('jobs').update({
                'location_bucket': None
            }).in_('id', batch).execute()
            print(f"  ... updated {min(i+100, len(updates_to_null))}/{len(updates_to_null)} jobs")

    return len(updates_to_null)


def backfill_non_us_remote_fixes(dry_run=False):
    """Re-evaluate location bucket for non-US remote jobs that got remote.

    Some jobs with "Remote - Mexico" or other non-US regions were incorrectly assigned
    to remote bucket due to double normalization. This function:
    1. Fetches all jobs with remote bucket that have non-US indicators
    2. Re-extracts locations using the raw location (fixed logic)
    3. Re-assigns bucket using fixed logic
    4. Updates jobs where new bucket is None (filtered)

    Returns the number of jobs that would be/were updated.
    """
    db = SupabaseClient()

    # Fetch jobs with remote bucket
    print("Fetching jobs with remote bucket to check for non-US remote...")
    result = db.client.table('jobs').select(
        'id, title, company_name, location, location_normalized, locations_list'
    ).eq('location_bucket', 'remote').execute()

    all_remote = result.data
    print(f"  Found {len(all_remote)} total remote jobs")


    updates_to_null = []
    for job in all_remote:
        location = job.get('location', '').lower()

        # Check if location contains non-US indicator
        if any(ind in location for ind in NON_US_INDICATORS):
            # Re-extract locations using raw location (fixed logic: no normalization first)
            locations = extract_locations(job.get('location', ''))
            new_bucket = assign_location_bucket_multi(locations) if locations else None

            # If new bucket is None (filtered) but old was remote, it's a false positive
            if new_bucket is None:
                updates_to_null.append(job['id'])
                if dry_run:
                    print(f"  [WOULD UPDATE] {job.get('company_name', 'N/A')} - {job.get('title', 'N/A')} ({job.get('location', 'N/A')})")
                else:
                    print(f"  [UPDATING] {job.get('company_name', 'N/A')} - {job.get('title', 'N/A')} ({job.get('location', 'N/A')})")

    print(f"\nFound {len(updates_to_null)} non-US remote false positives")

    if not dry_run and updates_to_null:
        # Batch update location_bucket = NULL
        for i in range(0, len(updates_to_null), 100):
            batch = updates_to_null[i:i+100]
            db.client.table('jobs').update({
                'location_bucket': None
            }).in_('id', batch).execute()
            print(f"  ... updated {min(i+100, len(updates_to_null))}/{len(updates_to_null)} jobs")

    return len(updates_to_null)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(
        description='Backfill filter fixes for title and location false positives'
    )
    parser.add_argument('--dry-run', action='store_true',
                        help='Preview changes without applying')
    parser.add_argument('--title', action='store_true',
                        help='Fix title false positives')
    parser.add_argument('--location', action='store_true',
                        help='Fix location false positives (empty locations)')
    parser.add_argument('--non-us-remote', action='store_true',
                        help='Fix non-US remote jobs incorrectly assigned to remote')
    args = parser.parse_args()

    if not args.title and not args.location and not args.non_us_remote:
        # Default: run all three
        args.title = True
        args.location = True
        args.non_us_remote = True

    print("=" * 60)
    print("Filter Fix Backfill Script")
    print("=" * 60)

    title_count = 0
    location_count = 0
    non_us_count = 0

    if args.title:
        print("\n=== Title Filter Backfill ===")
        title_count = backfill_title_fixes(dry_run=args.dry_run)

    if args.location:
        print("\n=== Location Filter Backfill (Empty Locations) ===")
        location_count = backfill_location_fixes(dry_run=args.dry_run)

    if args.non_us_remote:
        print("\n=== Non-US Remote Backfill ===")
        non_us_count = backfill_non_us_remote_fixes(dry_run=args.dry_run)

    print("\n" + "=" * 60)
    print("Summary")
    print("=" * 60)
    print(f"Title false positives: {title_count}")
    print(f"Location false positives (empty): {location_count}")
    print(f"Non-US remote false positives: {non_us_count}")
    print(f"Total: {title_count + location_count + non_us_count}")

    if args.dry_run:
        print("\n[DRY RUN] No changes applied. Run without --dry-run to apply fixes.")
    else:
        print("\n[COMPLETE] Fixes applied successfully.")

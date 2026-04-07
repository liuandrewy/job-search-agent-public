"""Backfill locations_list for all existing jobs.

Extracts all normalized locations from location_normalized (or location if not available)
and populates the new locations_list TEXT[] column.

Usage:
    python scripts/backfill_locations_list.py [--dry-run]

Examples:
    # Preview changes without writing
    python scripts/backfill_locations_list.py --dry-run

    # Apply backfill to all jobs
    python scripts/backfill_locations_list.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.storage.supabase_client import SupabaseClient
from src.processing.data_cleanup import extract_locations
from collections import Counter

def main():
    dry_run = '--dry-run' in sys.argv
    db = SupabaseClient()

    print("Backfilling locations_list for all jobs...\n")

    # Fetch all jobs
    jobs = []
    offset = 0
    while True:
        result = db.client.table('jobs').select(
            'id, location_normalized, location'
        ).range(offset, offset + 999).execute()

        jobs.extend(result.data or [])
        if len(result.data or []) < 1000:
            break
        offset += 1000
        print(f"  ... fetched {len(jobs)} so far")

    print(f"\nFetched {len(jobs)} total jobs\n")

    # Extract locations for each job
    updates = []
    multi_location_count = 0
    location_stats = Counter()

    for job in jobs:
        job_id = job['id']
        # Prefer location_normalized, fall back to raw location
        source = job.get('location_normalized') or job.get('location') or ''

        locations_list = extract_locations(source)

        if locations_list:
            updates.append({
                'id': job_id,
                'locations_list': locations_list,
            })

            # Track statistics
            if len(locations_list) > 1:
                multi_location_count += 1
                location_stats[f"{len(locations_list)} locations"] += 1

                if not dry_run:
                    print(f"[MULTI] {', '.join(locations_list)}")

    print(f"\nBackfill summary:")
    print(f"  Jobs with locations_list: {len(updates)}")
    print(f"  Multi-location jobs: {multi_location_count}")
    print(f"\nLocation distribution:")
    for key, count in sorted(location_stats.items(), key=lambda x: -x[1]):
        print(f"  {count:4d}  {key}")

    if dry_run:
        print(f"\n[DRY RUN] Would update {len(updates)} jobs")
        print("Run without --dry-run to apply changes")
        return

    # Apply updates
    print(f"\nApplying {len(updates)} updates to database...")
    for i, update in enumerate(updates, 1):
        db.client.table('jobs').update({
            'locations_list': update['locations_list']
        }).eq('id', update['id']).execute()

        if i % 500 == 0:
            print(f"  ... {i} updated")

    print(f"\nBackfill complete! Updated {len(updates)} jobs")

if __name__ == '__main__':
    main()

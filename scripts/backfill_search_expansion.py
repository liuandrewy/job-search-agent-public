"""
Backfill location_bucket and search_track on existing jobs.
Run once after migration 017. Does not re-score.

Usage: python -m scripts.backfill_search_expansion [--dry-run]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.processing.filters import assign_location_bucket, assign_search_track
from src.storage.supabase_client import SupabaseClient


def main():
    dry_run = '--dry-run' in sys.argv
    db = SupabaseClient()

    offset = 0
    total_updated = 0
    while True:
        page = (
            db.client.table('jobs')
            .select('id, title, location, location_bucket, search_track')
            .or_('location_bucket.is.null,search_track.is.null')
            .range(offset, offset + 999)
            .execute()
        )
        if not page.data:
            break

        for job in page.data:
            updates = {}
            if not job.get('location_bucket'):
                bucket = assign_location_bucket(job.get('location', ''))
                if bucket is not None:
                    updates['location_bucket'] = bucket
            if not job.get('search_track'):
                updates['search_track'] = assign_search_track(job.get('title', ''))

            if updates and not dry_run:
                db.client.table('jobs').update(updates).eq('id', job['id']).execute()
                total_updated += 1
            elif updates:
                print(f"[DRY RUN] {job['id']}: {updates}")
                total_updated += 1

        if len(page.data) < 1000:
            break
        offset += 1000

    print(f"{'[DRY RUN] ' if dry_run else ''}Updated {total_updated} jobs")


if __name__ == '__main__':
    main()

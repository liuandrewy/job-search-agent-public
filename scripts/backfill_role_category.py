"""Backfill role_category for all existing jobs based on title classification.

Usage: py scripts/backfill_role_category.py [--dry-run]
"""
import os
import sys
import argparse

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from supabase import create_client
from src.processing.filters import classify_role_category

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true', help='Print stats without writing')
    args = parser.parse_args()

    url = os.environ.get('SUPABASE_URL') or os.environ.get('NEXT_PUBLIC_SUPABASE_URL')
    key = os.environ.get('SUPABASE_SERVICE_KEY') or os.environ.get('SUPABASE_KEY') or os.environ.get('NEXT_PUBLIC_SUPABASE_ANON_KEY')
    if not url or not key:
        print("ERROR: Set SUPABASE_URL and SUPABASE_SERVICE_KEY env vars")
        sys.exit(1)

    sb = create_client(url, key)

    # Paginate through all jobs
    page_size = 1000
    offset = 0
    total = 0
    updated = 0
    category_counts: dict[str, int] = {}

    while True:
        resp = sb.table('jobs').select('id, title, role_category').range(offset, offset + page_size - 1).execute()
        rows = resp.data
        if not rows:
            break

        updates = []
        for row in rows:
            total += 1
            title = row.get('title') or ''
            new_cat = classify_role_category(title)
            category_counts[new_cat] = category_counts.get(new_cat, 0) + 1

            if row.get('role_category') != new_cat:
                updates.append({'id': row['id'], 'role_category': new_cat})

        if not args.dry_run and updates:
            # Batch update in chunks of 50
            for i in range(0, len(updates), 50):
                chunk = updates[i:i+50]
                for item in chunk:
                    sb.table('jobs').update({'role_category': item['role_category']}).eq('id', item['id']).execute()
                updated += len(chunk)
                print(f"  Updated {updated} jobs so far...")
        elif args.dry_run:
            updated += len(updates)

        offset += page_size
        if len(rows) < page_size:
            break

    print(f"\n{'DRY RUN - ' if args.dry_run else ''}Results:")
    print(f"  Total jobs scanned: {total}")
    print(f"  Jobs {'would be ' if args.dry_run else ''}updated: {updated}")
    print(f"\n  Category distribution:")
    for cat, count in sorted(category_counts.items(), key=lambda x: -x[1]):
        print(f"    {cat:25s} {count:5d}  ({100*count/total:.1f}%)")


if __name__ == '__main__':
    from dotenv import load_dotenv
    load_dotenv()
    main()

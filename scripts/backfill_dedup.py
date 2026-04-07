"""One-time backfill: mark duplicate jobs by (title, company_name) grouping.

For each group with >1 job sharing the same (title, company), elects a primary
and sets duplicate_of on the rest. Idempotent — safe to re-run.

Usage:
    python scripts/backfill_dedup.py [--dry-run]
"""

import os
import sys
from collections import defaultdict
from dotenv import load_dotenv

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

load_dotenv()

from supabase import create_client


def elect_primary(members):
    """Pick the best representative from a duplicate group.

    Priority (descending):
    1. Applied or tracked (never mark these as dupes)
    2. Has resume_fit_score (scored > unscored)
    3. Higher resume_fit_score
    4. Preferred location_bucket (austin > sf_ny > seattle/remote > other)
    5. Not hidden
    6. Earlier first_seen_at
    """
    loc_pref = {'austin': 3, 'sf_ny': 2, 'seattle': 1, 'remote': 1}

    def sort_key(job):
        return (
            1 if (job.get('is_applied') or job.get('application_id')) else 0,
            1 if job.get('resume_fit_score') is not None else 0,
            job.get('resume_fit_score') or 0,
            loc_pref.get(job.get('location_bucket') or '', 0),
            0 if job.get('is_hidden') else 1,
            job.get('first_seen_at', ''),
        )

    members.sort(key=sort_key, reverse=True)
    return members[0]


def main():
    dry_run = '--dry-run' in sys.argv

    url = os.environ['SUPABASE_URL']
    key = os.environ.get('SUPABASE_SERVICE_KEY') or os.environ.get('SUPABASE_SERVICE_ROLE_KEY')
    sb = create_client(url, key)

    # 1. Paginated fetch of ALL jobs
    print("Fetching all jobs...")
    all_jobs = []
    page_size = 1000
    offset = 0
    while True:
        page = sb.table('jobs').select(
            'id, title, company_name, resume_fit_score, location_bucket, '
            'is_hidden, is_applied, application_id, first_seen_at, duplicate_of'
        ).range(offset, offset + page_size - 1).execute()
        all_jobs.extend(page.data)
        if len(page.data) < page_size:
            break
        offset += page_size

    print(f"Fetched {len(all_jobs)} jobs")

    # 2. Group by (lower(title), lower(company_name))
    groups = defaultdict(list)
    for job in all_jobs:
        if not job.get('title') or not job.get('company_name'):
            continue
        key = (job['title'].strip().lower(), job['company_name'].strip().lower())
        groups[key].append(job)

    dupe_groups = {k: v for k, v in groups.items() if len(v) > 1}
    print(f"Found {len(dupe_groups)} duplicate groups")

    # 3. Process each group
    to_mark = []      # (job_id, primary_id)
    to_clear = []     # job_ids that should be primary (clear stale duplicate_of)

    for (title, company), members in dupe_groups.items():
        primary = elect_primary(members)

        for job in members:
            if job['id'] == primary['id']:
                # Ensure primary has no stale duplicate_of pointer
                if job.get('duplicate_of'):
                    to_clear.append(job['id'])
            else:
                # Only update if not already pointing to this primary
                if job.get('duplicate_of') != primary['id']:
                    to_mark.append((job['id'], primary['id']))

    print(f"Will mark {len(to_mark)} jobs as duplicates")
    print(f"Will clear {len(to_clear)} stale primary pointers")

    if dry_run:
        print("\n[DRY RUN] No changes made. Top 10 groups:")
        for i, ((title, company), members) in enumerate(
            sorted(dupe_groups.items(), key=lambda x: -len(x[1]))[:10]
        ):
            primary = elect_primary(members)
            print(f"  [{len(members)}x] {company} — {title[:60]}")
            print(f"    Primary: {primary['id'][:8]} (score={primary.get('resume_fit_score')}, loc={primary.get('location_bucket')})")
        return

    # 4. Batch update
    updated = 0
    for i, (job_id, primary_id) in enumerate(to_mark):
        sb.table('jobs').update({'duplicate_of': primary_id}).eq('id', job_id).execute()
        updated += 1
        if (i + 1) % 100 == 0:
            print(f"  Progress: {i + 1}/{len(to_mark)} marked")

    # Clear stale pointers
    for job_id in to_clear:
        sb.table('jobs').update({'duplicate_of': None}).eq('id', job_id).execute()

    print(f"\nDone! Marked {updated} jobs as duplicates, cleared {len(to_clear)} stale pointers")


if __name__ == '__main__':
    main()

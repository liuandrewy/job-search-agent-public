"""Fix circular duplicate_of references in the jobs table.

Finds all pairs where A.duplicate_of = B AND B.duplicate_of = A,
elects a primary using the same logic as _elect_dedup_primary(),
clears the primary's duplicate_of, and optionally propagates scores.

Also marks affected primary jobs for rescoring via flagged_for_rescore.

Usage:
    python scripts/fix_circular_duplicates.py --dry-run   # Preview changes
    python scripts/fix_circular_duplicates.py              # Apply fixes
"""

import argparse
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.stdout.reconfigure(encoding='utf-8')

from src.storage.supabase_client import SupabaseClient


def fetch_all_with_duplicate_of(db: SupabaseClient) -> list[dict]:
    """Fetch all jobs where duplicate_of is not null, paginated."""
    jobs = []
    offset = 0
    while True:
        page = (db.client.table('jobs')
            .select('id, title, company_name, resume_fit_score, location_bucket, '
                    'is_hidden, is_applied, application_id, first_seen_at, duplicate_of')
            .not_.is_('duplicate_of', 'null')
            .range(offset, offset + 999)
            .execute())
        jobs.extend(page.data)
        if len(page.data) < 1000:
            break
        offset += 1000
    return jobs


def find_circular_pairs(jobs: list[dict]) -> list[tuple[dict, dict]]:
    """Find all circular pairs (A→B and B→A)."""
    by_id = {j['id']: j for j in jobs}
    seen = set()
    pairs = []

    for job in jobs:
        dup_id = job['duplicate_of']
        if dup_id in by_id:
            partner = by_id[dup_id]
            if partner['duplicate_of'] == job['id']:
                pair_key = tuple(sorted([job['id'], partner['id']]))
                if pair_key not in seen:
                    seen.add(pair_key)
                    pairs.append((job, partner))
    return pairs


def elect_primary(a: dict, b: dict) -> tuple[dict, dict]:
    """Elect primary from a pair using same logic as _elect_dedup_primary.
    Returns (primary, secondary).
    """
    primary = SupabaseClient._elect_dedup_primary([a, b])
    secondary = b if primary['id'] == a['id'] else a
    return primary, secondary


def main():
    parser = argparse.ArgumentParser(description='Fix circular duplicate_of references')
    parser.add_argument('--dry-run', action='store_true', help='Preview changes without applying')
    args = parser.parse_args()

    db = SupabaseClient()

    print("Fetching all jobs with duplicate_of set...")
    jobs = fetch_all_with_duplicate_of(db)
    print(f"  Found {len(jobs)} jobs with duplicate_of set")

    print("Finding circular pairs...")
    pairs = find_circular_pairs(jobs)
    print(f"  Found {len(pairs)} circular pairs")

    if not pairs:
        print("No circular references found. Nothing to do.")
        return

    # Count scored jobs that are invisible due to circular refs
    scored_invisible = 0
    for a, b in pairs:
        if a.get('resume_fit_score') and a['resume_fit_score'] >= 6:
            scored_invisible += 1
        if b.get('resume_fit_score') and b['resume_fit_score'] >= 6:
            scored_invisible += 1
    print(f"  Scored jobs (>=6) invisible due to circular refs: {scored_invisible}")

    # Process each pair
    cleared = 0
    score_propagated = 0
    flagged_for_rescore = 0

    for a, b in pairs:
        primary, secondary = elect_primary(a, b)

        if args.dry_run:
            p_score = primary.get('resume_fit_score') or '-'
            s_score = secondary.get('resume_fit_score') or '-'
            print(f"  PAIR: '{primary.get('title')}' @ {primary.get('company_name')}")
            print(f"    Primary:   {primary['id'][:12]}... (score={p_score}, loc={primary.get('location_bucket')})")
            print(f"    Secondary: {secondary['id'][:12]}... (score={s_score}, loc={secondary.get('location_bucket')})")

            # Check if score propagation needed
            s_raw = secondary.get('resume_fit_score')
            p_raw = primary.get('resume_fit_score')
            if s_raw is not None and (p_raw is None or s_raw > p_raw):
                print(f"    -> Would propagate score {s_raw} from secondary to primary")
                score_propagated += 1
            cleared += 1
        else:
            # 1. Clear primary's duplicate_of
            db.client.table('jobs').update({'duplicate_of': None}).eq('id', primary['id']).execute()

            # 2. Ensure secondary points to primary
            db.client.table('jobs').update({'duplicate_of': primary['id']}).eq('id', secondary['id']).execute()

            # 3. Propagate score if secondary has better score
            s_score = secondary.get('resume_fit_score')
            p_score = primary.get('resume_fit_score')
            if s_score is not None and (p_score is None or s_score > p_score):
                db.client.table('jobs').update({
                    'resume_fit_score': s_score,
                    'flagged_for_rescore': True
                }).eq('id', primary['id']).execute()
                score_propagated += 1
                flagged_for_rescore += 1
                print(f"  Propagated score {s_score} -> primary {primary['id'][:12]}... ({primary.get('title')} @ {primary.get('company_name')})")
            else:
                # Flag primary for rescoring if it doesn't have a score yet
                if p_score is None:
                    db.client.table('jobs').update({'flagged_for_rescore': True}).eq('id', primary['id']).execute()
                    flagged_for_rescore += 1

            cleared += 1

    print(f"\n{'DRY RUN ' if args.dry_run else ''}Summary:")
    print(f"  Circular pairs fixed: {cleared}")
    print(f"  Scores propagated: {score_propagated}")
    if not args.dry_run:
        print(f"  Jobs flagged for rescore: {flagged_for_rescore}")

    # Verify no circular pairs remain
    if not args.dry_run:
        print("\nVerifying no circular pairs remain...")
        jobs_after = fetch_all_with_duplicate_of(db)
        pairs_after = find_circular_pairs(jobs_after)
        print(f"  Circular pairs remaining: {len(pairs_after)}")
        if pairs_after:
            print("  WARNING: Some circular pairs still exist!")
            for a, b in pairs_after[:5]:
                print(f"    {a['id'][:12]} <-> {b['id'][:12]}")
        else:
            print("  All circular references resolved.")


if __name__ == '__main__':
    main()

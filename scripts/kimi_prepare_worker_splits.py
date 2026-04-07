#!/usr/bin/env python3
"""Build non-overlapping worker ID files for Kimi sequential grading."""

import json
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from dotenv import load_dotenv
load_dotenv()

from src.storage.supabase_client import SupabaseClient


PAGE_SIZE = 1000
SCORED_CHECK_CHUNK = 200


def fetch_candidate_jobs(db, triage_pass=True, min_score=None):
    """Fetch jobs that satisfy base eligibility for sequential Kimi grading."""
    rows = []
    offset = 0
    while True:
        query = (
            db.client.table('jobs')
            .select('id, resume_fit_score, updated_at')
            .eq('is_hidden', False)
            .eq('passes_title_filter', True)
            .is_('duplicate_of', 'null')
            .not_.is_('description_full', 'null')
        )
        if min_score is not None:
            query = query.gte('resume_fit_score', min_score)
        elif triage_pass:
            query = query.eq('triage_verdict', 'PASS')
        else:
            query = query.not_.is_('resume_fit_score', 'null')
        page = (
            query
            .order('resume_fit_score', desc=True)
            .order('updated_at', desc=True)
            .order('id')
            .range(offset, offset + PAGE_SIZE - 1)
            .execute()
        )
        batch = page.data or []
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < PAGE_SIZE:
            break
        offset += PAGE_SIZE
    return rows


def fetch_scored_ids(db, job_ids):
    """Return set(job_id) that already has any requirement_matches row."""
    scored = set()
    for i in range(0, len(job_ids), SCORED_CHECK_CHUNK):
        chunk = job_ids[i:i + SCORED_CHECK_CHUNK]
        rows = (
            db.client.table('requirement_matches')
            .select('job_id')
            .in_('job_id', chunk)
            .execute()
            .data
        )
        scored.update(r['job_id'] for r in rows if r.get('job_id'))
    return scored


def split_worker_ids(ids):
    """Deterministic alternating split, preserving sorted input priority."""
    return ids[::2], ids[1::2]


def write_ids(path, ids):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(ids, f, indent=2, ensure_ascii=False)


def main():
    import argparse

    parser = argparse.ArgumentParser(description='Prepare worker A/B ID snapshots for Kimi sequential grading.')
    parser.add_argument('--min-score', type=int, default=None, help='Minimum resume_fit_score (overrides --triage-pass)')
    parser.add_argument('--triage-pass', action=argparse.BooleanOptionalAction, default=True, help='Only process triage-PASS jobs (default: true)')
    parser.add_argument('--limit', type=int, default=0, help='Max remaining IDs to split (0 = all)')
    parser.add_argument('--out-a', default='_kimi_worker_A_ids.json', help='Output file for worker A IDs')
    parser.add_argument('--out-b', default='_kimi_worker_B_ids.json', help='Output file for worker B IDs')
    parser.add_argument('--out-all', default='_kimi_unscored_ids.json', help='Output file for all remaining IDs')
    parser.add_argument('--dry-run', action='store_true', help='Print counts only; do not write files')
    args = parser.parse_args()

    db = SupabaseClient()

    candidates = fetch_candidate_jobs(db, triage_pass=args.triage_pass, min_score=args.min_score)
    candidate_ids = [r['id'] for r in candidates if r.get('id')]
    scored_ids = fetch_scored_ids(db, candidate_ids)

    remaining_ids = [job_id for job_id in candidate_ids if job_id not in scored_ids]
    if args.limit and args.limit > 0:
        remaining_ids = remaining_ids[:args.limit]

    worker_a_ids, worker_b_ids = split_worker_ids(remaining_ids)
    overlap = set(worker_a_ids).intersection(worker_b_ids)

    print('=== Kimi Worker Split ===')
    if args.min_score is not None:
        print(f'Min score: {args.min_score}')
    else:
        print(f'Triage pass: {args.triage_pass}')
    print(f'Candidates (base eligible): {len(candidate_ids)}')
    print(f'Already scored (any model): {len(scored_ids)}')
    print(f'Remaining: {len(remaining_ids)}')
    print(f'Worker A IDs: {len(worker_a_ids)}')
    print(f'Worker B IDs: {len(worker_b_ids)}')
    print(f'Overlap A&B: {len(overlap)}')
    if overlap:
        print('ERROR: Non-empty overlap detected in split.', file=sys.stderr)
        sys.exit(1)

    if args.dry_run:
        print('Dry run enabled; no files written.')
        return

    write_ids(args.out_all, remaining_ids)
    write_ids(args.out_a, worker_a_ids)
    write_ids(args.out_b, worker_b_ids)

    print(f'Wrote: {args.out_all}, {args.out_a}, {args.out_b}')


if __name__ == '__main__':
    main()

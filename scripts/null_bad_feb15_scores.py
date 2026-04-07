"""
Null bad resume match scores from Feb 15 scoring run.

Criteria for nulling:
1. resume_fit_reasoning < 200 chars, OR
2. resume_fit_reasoning contains placeholder text ("See fit dimensions", "See skills gap", etc.)

These jobs will become eligible for re-scoring on the next run (resume_fit_score IS NULL).

Usage:
    python scripts/null_bad_feb15_scores.py --dry-run   # Preview only
    python scripts/null_bad_feb15_scores.py              # Execute nulling
"""

import sys
import os
import argparse
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from src.storage.supabase_client import SupabaseClient

MIN_REASONING_LENGTH = 200
BANNED_PHRASES = [
    'See fit dimensions',
    'See skills gap',
    'See above',
    'Varies by company',
    'Unknown',
]

# Score columns to null
SCORE_COLUMNS = {
    'resume_fit_score': None,
    'resume_likelihood_score': None,
    'resume_fit_reasoning': None,
    'resume_skills_gap': None,
    'resume_role_fit': None,
    'resume_seniority_fit': None,
    'resume_industry_fit': None,
    'resume_skills_fit': None,
    'resume_energy_fit': None,
    'resume_autonomy_fit': None,
    'resume_sustainability_fit': None,
    'resume_description_quality': None,
    'resume_seniority_match': None,
    'resume_salary_available': None,
    'resume_scored_at': None,
    'resume_scored_by': None,
}


def main():
    parser = argparse.ArgumentParser(description='Null bad Feb 15 resume match scores')
    parser.add_argument('--dry-run', action='store_true', help='Preview without modifying')
    parser.add_argument('--date', default='2026-02-15', help='Date to filter scores (default: 2026-02-15)')
    parser.add_argument('--min-length', type=int, default=MIN_REASONING_LENGTH,
                        help=f'Minimum reasoning length (default: {MIN_REASONING_LENGTH})')
    args = parser.parse_args()

    db = SupabaseClient()

    # Fetch all scored jobs from the target date
    date_start = f"{args.date}T00:00:00Z"
    date_end = f"{args.date}T23:59:59Z"

    print(f"Fetching scores from {args.date}...")

    all_jobs = []
    offset = 0
    while True:
        result = (db.client.table('jobs')
                  .select('id, title, company_name, resume_fit_score, resume_fit_reasoning, resume_scored_at')
                  .not_.is_('resume_fit_score', 'null')
                  .gte('resume_scored_at', date_start)
                  .lte('resume_scored_at', date_end)
                  .range(offset, offset + 999)
                  .execute())
        all_jobs.extend(result.data)
        if len(result.data) < 1000:
            break
        offset += 1000

    print(f"Found {len(all_jobs)} scored jobs from {args.date}")

    # Identify bad scores
    bad_short = []
    bad_placeholder = []
    good = []

    for job in all_jobs:
        reasoning = job.get('resume_fit_reasoning') or ''
        is_short = len(reasoning) < args.min_length
        has_placeholder = any(phrase.lower() in reasoning.lower() for phrase in BANNED_PHRASES)

        if is_short or has_placeholder:
            reasons = []
            if is_short:
                reasons.append(f"short ({len(reasoning)}ch)")
                bad_short.append(job)
            if has_placeholder:
                matched = [p for p in BANNED_PHRASES if p.lower() in reasoning.lower()]
                reasons.append(f"placeholder: {matched}")
                bad_placeholder.append(job)
        else:
            good.append(job)

    # Deduplicate (a job can be both short and have placeholders)
    bad_ids = set()
    bad_jobs = []
    for job in bad_short + bad_placeholder:
        if job['id'] not in bad_ids:
            bad_ids.add(job['id'])
            bad_jobs.append(job)

    print(f"\n=== Analysis ===")
    print(f"Total scored on {args.date}: {len(all_jobs)}")
    print(f"Good scores (keeping): {len(good)}")
    print(f"Bad scores (nulling): {len(bad_jobs)}")
    print(f"  - Short reasoning (<{args.min_length} chars): {len(bad_short)}")
    print(f"  - Placeholder text: {len(bad_placeholder)}")

    if bad_jobs:
        print(f"\n--- Sample bad scores ---")
        for job in bad_jobs[:10]:
            reasoning = job.get('resume_fit_reasoning') or ''
            print(f"  [{job['resume_fit_score']}] {job['title']} @ {job['company_name']}")
            print(f"      Reasoning ({len(reasoning)}ch): {reasoning[:100]}...")

    if args.dry_run:
        print(f"\n[DRY RUN] Would null {len(bad_jobs)} scores. Run without --dry-run to execute.")
        return

    if not bad_jobs:
        print("\nNo bad scores to null. Done.")
        return

    # Null the bad scores
    print(f"\nNulling {len(bad_jobs)} bad scores...")
    nulled = 0
    errors = 0

    for job in bad_jobs:
        try:
            db.client.table('jobs').update(SCORE_COLUMNS).eq('id', job['id']).execute()
            nulled += 1
        except Exception as e:
            print(f"  ERROR nulling {job['id']}: {e}")
            errors += 1

    print(f"\n=== Done ===")
    print(f"Nulled: {nulled}")
    print(f"Errors: {errors}")
    print(f"These {nulled} jobs are now eligible for re-scoring on the next run.")


if __name__ == '__main__':
    main()

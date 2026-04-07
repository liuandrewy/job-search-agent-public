#!/usr/bin/env python3
"""Null resume match columns on jobs with bad-format scoring for rescore.

Targets jobs that:
- is_hidden = false
- location_bucket IS NOT NULL
- passes_title_filter = true
- Have bad-format reasoning: resume_energy_fit IS NULL OR
  resume_fit_reasoning NOT LIKE '%VERDICT:%'

This lets "new only" mode in resume_match.md pick them up on the next scoring run.

Usage:
    python scripts/null_bad_scores.py          # dry run (count only)
    python scripts/null_bad_scores.py --execute # actually null the scores
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from src.storage.supabase_client import SupabaseClient

SCORE_COLUMNS = [
    'resume_fit_score', 'resume_fit_reasoning', 'resume_skills_gap',
    'resume_role_fit', 'resume_seniority_fit', 'resume_industry_fit',
    'resume_skills_fit', 'resume_energy_fit', 'resume_autonomy_fit',
    'resume_sustainability_fit', 'resume_likelihood_score',
    'resume_description_quality', 'resume_seniority_match',
    'resume_salary_available', 'resume_scored_at', 'resume_scored_by',
]


def find_bad_scores(db):
    """Find jobs with bad-format scoring that need rescore."""
    # Query: scored jobs that are visible, have location bucket, pass title filter,
    # AND have bad-format reasoning (missing dimensions or VERDICT)
    result = db.client.table('jobs').select(
        'id, title, resume_fit_score, resume_energy_fit, resume_fit_reasoning'
    ).eq(
        'is_hidden', False
    ).not_.is_(
        'location_bucket', 'null'
    ).eq(
        'passes_title_filter', True
    ).not_.is_(
        'resume_fit_score', 'null'  # must be scored
    ).is_(
        'resume_energy_fit', 'null'  # missing dimension = bad format
    ).limit(1000).execute()

    bad_jobs = result.data or []

    # Also find jobs where reasoning doesn't contain VERDICT:
    result2 = db.client.table('jobs').select(
        'id, title, resume_fit_score, resume_energy_fit, resume_fit_reasoning'
    ).eq(
        'is_hidden', False
    ).not_.is_(
        'location_bucket', 'null'
    ).eq(
        'passes_title_filter', True
    ).not_.is_(
        'resume_fit_score', 'null'
    ).not_.is_(
        'resume_energy_fit', 'null'  # has dimensions, but check reasoning format
    ).limit(1000).execute()

    for job in (result2.data or []):
        reasoning = job.get('resume_fit_reasoning') or ''
        if 'VERDICT:' not in reasoning:
            bad_jobs.append(job)

    # Deduplicate by id
    seen = set()
    unique = []
    for job in bad_jobs:
        if job['id'] not in seen:
            seen.add(job['id'])
            unique.append(job)

    return unique


def null_scores(db, job_ids):
    """Null all resume match columns for given job IDs."""
    null_data = {col: None for col in SCORE_COLUMNS}
    nulled = 0

    for job_id in job_ids:
        try:
            db.client.table('jobs').update(null_data).eq('id', job_id).execute()
            nulled += 1
        except Exception as e:
            print(f"  [ERROR] Failed to null {job_id}: {e}")

    return nulled


def main():
    parser = argparse.ArgumentParser(description='Null bad-format resume scores for rescore')
    parser.add_argument('--execute', action='store_true', help='Actually null the scores (default: dry run)')
    args = parser.parse_args()

    db = SupabaseClient()

    print("Finding jobs with bad-format scoring...")
    bad_jobs = find_bad_scores(db)
    print(f"Found {len(bad_jobs)} jobs with bad-format scores")

    if not bad_jobs:
        print("Nothing to do.")
        return

    # Show sample
    print("\nSample (first 5):")
    for job in bad_jobs[:5]:
        has_energy = job.get('resume_energy_fit') is not None
        has_verdict = 'VERDICT:' in (job.get('resume_fit_reasoning') or '')
        print(f"  score={job['resume_fit_score']} energy={has_energy} verdict={has_verdict} | {job['title']}")

    if not args.execute:
        print(f"\nDRY RUN: Would null {len(bad_jobs)} jobs. Run with --execute to apply.")
        return

    print(f"\nNulling scores on {len(bad_jobs)} jobs...")
    job_ids = [j['id'] for j in bad_jobs]
    nulled = null_scores(db, job_ids)
    print(f"Done. Nulled {nulled}/{len(bad_jobs)} jobs for rescore.")

    # Verify
    count_result = db.client.table('jobs').select(
        'id', count='exact'
    ).eq(
        'is_hidden', False
    ).not_.is_(
        'location_bucket', 'null'
    ).eq(
        'passes_title_filter', True
    ).is_(
        'resume_fit_score', 'null'
    ).execute()
    print(f"Total rescore pool: {count_result.count} jobs with NULL resume_fit_score")


if __name__ == '__main__':
    main()

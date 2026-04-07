"""Create a stratified benchmark set of 50 jobs for LLM scoring quality evaluation.

Pulls jobs from Supabase that already have resume_fit_score and description_full,
stratifies them into 5 score buckets (1-2, 3-4, 5-6, 7-8, 9-10), and saves
the sample along with career profile and job profile context.

Usage:
    python -m scripts.benchmark.create_benchmark_set
    python -m scripts.benchmark.create_benchmark_set --force
"""

import argparse
import json
import os
import random
import sys
from datetime import datetime, timezone

# Allow imports from project root
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from src.storage.supabase_client import SupabaseClient

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
OUTPUT_DIR = os.path.join(PROJECT_ROOT, 'benchmarks')
OUTPUT_PATH = os.path.join(OUTPUT_DIR, 'benchmark_jobs.json')
CAREER_PROFILE_PATH = os.path.join(PROJECT_ROOT, 'career profile.md')

JOB_FIELDS = (
    'id, title, company_name, location, description_full, description_snippet, '
    'salary_text, department, search_track, source, is_remote, '
    'resume_fit_score, resume_likelihood_score, resume_role_fit, '
    'resume_seniority_fit, resume_industry_fit, resume_skills_fit, '
    'resume_fit_reasoning, resume_skills_gap, resume_scored_by'
)

SCORE_BUCKETS = {
    '1-2': (1, 2),
    '3-4': (3, 4),
    '5-6': (5, 6),
    '7-8': (7, 8),
    '9-10': (9, 10),
}

SAMPLE_PER_BUCKET = 10


def fetch_all_scored_jobs(db: SupabaseClient) -> list:
    """Fetch all non-hidden jobs that have both resume_fit_score and description_full.

    Uses offset pagination to handle Supabase's 1000-row limit.
    """
    jobs = []
    offset = 0
    page_size = 1000

    while True:
        page = (db.client.table('jobs')
            .select(JOB_FIELDS)
            .eq('is_hidden', False)
            .not_.is_('resume_fit_score', 'null')
            .not_.is_('description_full', 'null')
            .range(offset, offset + page_size - 1)
            .execute())
        jobs.extend(page.data)
        print(f"  Fetched page {offset // page_size + 1}: {len(page.data)} jobs (total so far: {len(jobs)})")
        if len(page.data) < page_size:
            break
        offset += page_size

    return jobs


def stratified_sample(jobs: list) -> tuple:
    """Split jobs into score buckets and sample up to SAMPLE_PER_BUCKET from each.

    Returns:
        (sampled_jobs, bucket_counts) where bucket_counts maps bucket label to count sampled.
    """
    buckets = {label: [] for label in SCORE_BUCKETS}

    for job in jobs:
        score = job.get('resume_fit_score')
        if score is None:
            continue
        for label, (low, high) in SCORE_BUCKETS.items():
            if low <= score <= high:
                buckets[label].append(job)
                break

    print("\nBucket distribution (before sampling):")
    for label in SCORE_BUCKETS:
        print(f"  {label}: {len(buckets[label])} jobs")

    sampled = []
    bucket_counts = {}
    for label in SCORE_BUCKETS:
        pool = buckets[label]
        n = min(SAMPLE_PER_BUCKET, len(pool))
        chosen = random.sample(pool, n)
        sampled.extend(chosen)
        bucket_counts[label] = n

    print("\nBucket distribution (after sampling):")
    for label, count in bucket_counts.items():
        print(f"  {label}: {count} jobs")

    return sampled, bucket_counts


def load_career_profile() -> str:
    """Load the career profile markdown from disk."""
    if not os.path.exists(CAREER_PROFILE_PATH):
        print(f"WARNING: Career profile not found at {CAREER_PROFILE_PATH}")
        return ""
    with open(CAREER_PROFILE_PATH, 'r', encoding='utf-8') as f:
        return f.read()


def load_job_profile(db: SupabaseClient) -> dict:
    """Load the job profile from the job_profile table in Supabase."""
    try:
        result = db.client.table('job_profile').select('*').eq('user_id', 'default').single().execute()
        if result.data:
            return {
                'background': result.data.get('background', ''),
                'target_criteria': result.data.get('target_criteria', ''),
                'exclusion_criteria': result.data.get('exclusion_criteria', ''),
                'feedback_preferences': result.data.get('feedback_preferences', ''),
            }
    except Exception as e:
        print(f"WARNING: Failed to load job profile from DB: {e}")

    return {
        'background': '',
        'target_criteria': '',
        'exclusion_criteria': '',
        'feedback_preferences': '',
    }


def format_job_for_output(job: dict) -> dict:
    """Reshape a job record into the benchmark output format.

    Moves score-related fields into a nested reference_scores dict.
    """
    score_fields = [
        'resume_fit_score', 'resume_likelihood_score', 'resume_role_fit',
        'resume_seniority_fit', 'resume_industry_fit', 'resume_skills_fit',
        'resume_fit_reasoning', 'resume_skills_gap', 'resume_scored_by',
    ]

    reference_scores = {}
    for field in score_fields:
        reference_scores[field] = job.get(field)

    return {
        'id': job['id'],
        'title': job.get('title'),
        'company_name': job.get('company_name'),
        'location': job.get('location'),
        'description_full': job.get('description_full'),
        'description_snippet': job.get('description_snippet'),
        'salary_text': job.get('salary_text'),
        'department': job.get('department'),
        'search_track': job.get('search_track'),
        'source': job.get('source'),
        'is_remote': job.get('is_remote'),
        'reference_scores': reference_scores,
    }


def main():
    parser = argparse.ArgumentParser(
        description='Create a stratified benchmark set of 50 jobs for LLM scoring evaluation.'
    )
    parser.add_argument(
        '--force', action='store_true',
        help='Overwrite existing benchmark file without confirmation.'
    )
    args = parser.parse_args()

    # Check for existing output
    if os.path.exists(OUTPUT_PATH) and not args.force:
        print(f"WARNING: {OUTPUT_PATH} already exists.")
        response = input("Overwrite? [y/N] ").strip().lower()
        if response != 'y':
            print("Aborted.")
            sys.exit(0)

    print("Connecting to Supabase...")
    db = SupabaseClient()

    # 1. Fetch all scored jobs with descriptions
    print("\nFetching scored jobs with descriptions...")
    all_jobs = fetch_all_scored_jobs(db)
    print(f"\nTotal scored jobs with descriptions: {len(all_jobs)}")

    if not all_jobs:
        print("ERROR: No scored jobs with descriptions found. Nothing to benchmark.")
        sys.exit(1)

    # 2. Stratified sampling
    print("\nPerforming stratified sampling...")
    sampled_jobs, bucket_counts = stratified_sample(all_jobs)
    print(f"\nFinal sample size: {len(sampled_jobs)} jobs")

    # 3. Load career profile
    print("\nLoading career profile...")
    career_profile = load_career_profile()
    if career_profile:
        print(f"  Loaded {len(career_profile)} characters from career profile.md")
    else:
        print("  No career profile loaded (file missing or empty)")

    # 4. Load job profile from DB
    print("Loading job profile from database...")
    job_profile = load_job_profile(db)
    non_empty = sum(1 for v in job_profile.values() if v)
    print(f"  Loaded job profile ({non_empty}/4 fields populated)")

    # 5. Format and save output
    output = {
        'created_at': datetime.now(timezone.utc).isoformat(),
        'total_jobs': len(sampled_jobs),
        'buckets': bucket_counts,
        'career_profile': career_profile,
        'job_profile': job_profile,
        'jobs': [format_job_for_output(job) for job in sampled_jobs],
    }

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    with open(OUTPUT_PATH, 'w', encoding='utf-8') as f:
        json.dump(output, f, indent=2, ensure_ascii=False, default=str)

    print(f"\nBenchmark set saved to {OUTPUT_PATH}")
    file_size_mb = os.path.getsize(OUTPUT_PATH) / (1024 * 1024)
    print(f"File size: {file_size_mb:.1f} MB")
    print("Done.")


if __name__ == '__main__':
    main()

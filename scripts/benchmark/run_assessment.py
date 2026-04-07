"""Run honest-assessment benchmark across multiple LLM providers.

Loads benchmark jobs, generates realistic career assessments for each,
and saves per-model results for quality comparison.

Usage:
    python -m scripts.benchmark.run_assessment --models claude-opus,gemini-flash
    python -m scripts.benchmark.run_assessment --models claude-opus,gemini-flash --count 20
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from scripts.benchmark.providers import get_provider

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
BENCHMARK_PATH = os.path.join(PROJECT_ROOT, 'benchmarks', 'benchmark_jobs.json')
RESULTS_DIR = os.path.join(PROJECT_ROOT, 'benchmarks', 'results')

SYSTEM_PROMPT = """You are a brutally honest career advisor. The user is considering applying to a specific job. Given their profile and the job details, provide a realistic assessment.

Be direct and honest — don't sugarcoat, but be constructive. Write in second person ("you").

Structure your response with these sections (use these exact headers):

**Interview Chances: X-Y%**
Give a realistic percentage range for getting an interview. Be honest — most applications get rejected.

**What Works in Your Favor**
Bullet the 2-4 strongest points of alignment between the profile and this role.

**What Works Against You**
Bullet the 2-4 biggest gaps or concerns a hiring manager would have.

**Recommended Angle**
If they apply, what positioning or narrative should they lead with? What should the cover letter emphasize? 2-3 sentences.

**Bottom Line**
One sentence: Is this worth applying to? Be direct.

Keep the total response under 300 words. No fluff."""


def build_assessment_prompt(job: dict, job_profile: dict) -> str:
    description = job.get('description_full') or job.get('description_snippet') or 'No description available'
    desc_truncated = description[:6000] + '...' if len(description) > 6000 else description

    return f"""CANDIDATE PROFILE:
Background: {job_profile.get('background', 'Strategy & Operations professional with ~12 years experience')}
Target roles: {job_profile.get('target_criteria', 'Strategy & Ops, BizOps, CoS, Program Management at tech companies')}
Exclusions: {job_profile.get('exclusion_criteria', 'Functional ops, engineering, sales, entry-level')}

JOB DETAILS:
Title: {job['title']}
Company: {job['company_name']}
Location: {job.get('location', 'Not specified')}
Salary: {job.get('salary_text', 'Not listed')}
Department: {job.get('department', 'Not specified')}

Description:
{desc_truncated}

Give me your honest assessment."""


def load_benchmark_data() -> dict:
    """Load the benchmark jobs JSON file."""
    if not os.path.exists(BENCHMARK_PATH):
        print(f"ERROR: Benchmark file not found at {BENCHMARK_PATH}")
        print("Run `python -m scripts.benchmark.create_benchmark_set` first.")
        sys.exit(1)

    with open(BENCHMARK_PATH, 'r', encoding='utf-8') as f:
        return json.load(f)


def select_jobs(data: dict, count: int) -> list:
    """Sort jobs by reference resume_fit_score descending, take top N."""
    jobs = data.get('jobs', [])
    jobs_sorted = sorted(
        jobs,
        key=lambda j: j.get('reference_scores', {}).get('resume_fit_score', 0) or 0,
        reverse=True,
    )
    return jobs_sorted[:count]


def run_assessment_for_model(model_name: str, jobs: list, job_profile: dict) -> dict:
    """Run assessment generation for all jobs with a single model."""
    print(f"\n{'='*60}")
    print(f"  Model: {model_name}")
    print(f"  Jobs:  {len(jobs)}")
    print(f"{'='*60}")

    provider = get_provider(model_name)
    results = []

    for i, job in enumerate(jobs, 1):
        title = job.get('title', 'Unknown')
        company = job.get('company_name', 'Unknown')
        ref_score = job.get('reference_scores', {}).get('resume_fit_score', '?')
        print(f"  [{i}/{len(jobs)}] {title} @ {company} (ref score: {ref_score})")

        user_prompt = build_assessment_prompt(job, job_profile)

        try:
            result = provider.complete(
                system=SYSTEM_PROMPT,
                user=user_prompt,
                json_mode=False,
                temperature=0.7,
                max_tokens=1024,
            )
            results.append({
                'job_id': job['id'],
                'title': title,
                'company': company,
                'assessment': result.content,
                'latency_ms': result.latency_ms,
                'tokens': {
                    'prompt': result.usage.get('prompt_tokens', 0),
                    'completion': result.usage.get('completion_tokens', 0),
                    'total': result.usage.get('total_tokens', 0),
                },
            })
            print(f"           {result.latency_ms}ms, {result.usage.get('total_tokens', 0)} tokens")
        except Exception as e:
            print(f"           ERROR: {e}")
            results.append({
                'job_id': job['id'],
                'title': title,
                'company': company,
                'assessment': f"ERROR: {e}",
                'latency_ms': 0,
                'tokens': {'prompt': 0, 'completion': 0, 'total': 0},
            })

    return {
        'model_name': model_name,
        'model_id': provider.model_id,
        'generated_at': datetime.now(timezone.utc).isoformat(),
        'total_jobs': len(jobs),
        'results': results,
    }


def save_results(output: dict, model_name: str):
    """Save results to benchmarks/results/assessment_{model_name}.json."""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    path = os.path.join(RESULTS_DIR, f'assessment_{model_name}.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    print(f"\n  Saved: {path}")


def main():
    parser = argparse.ArgumentParser(
        description='Run honest-assessment benchmark across LLM providers.'
    )
    parser.add_argument(
        '--models', required=True,
        help='Comma-separated list of model names (e.g. claude-opus,gemini-flash)'
    )
    parser.add_argument(
        '--count', type=int, default=20,
        help='Number of top-scoring jobs to assess (default: 20)'
    )
    args = parser.parse_args()

    model_names = [m.strip() for m in args.models.split(',') if m.strip()]
    if not model_names:
        print("ERROR: No models specified.")
        sys.exit(1)

    # Load benchmark data
    print("Loading benchmark data...")
    data = load_benchmark_data()
    job_profile = data.get('job_profile', {})
    jobs = select_jobs(data, args.count)
    print(f"Selected {len(jobs)} jobs (sorted by reference score, descending)")

    # Run each model
    for model_name in model_names:
        try:
            output = run_assessment_for_model(model_name, jobs, job_profile)
            save_results(output, model_name)
        except Exception as e:
            print(f"\nERROR running model {model_name}: {e}")
            continue

    print("\nDone.")


if __name__ == '__main__':
    main()

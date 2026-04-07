"""Run cover-letter generation benchmark across multiple LLM providers.

Loads benchmark jobs, generates tailored cover letters for each,
and saves per-model results for quality comparison.

Usage:
    python -m scripts.benchmark.run_cover_letters --models claude-opus,gemini-flash
    python -m scripts.benchmark.run_cover_letters --models claude-opus,gemini-flash --count 10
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

SYSTEM_PROMPT = """You are writing a cover letter for a job application. Write a concise, authentic 3-paragraph cover letter.

Rules:
1. No boilerplate. Do not start with "I am writing to express my interest" or similar. Start with something specific about the company or role.
2. Be direct. Every sentence should carry information. No filler.
3. 3 paragraphs max:
   - Para 1: Why this company/role caught your attention (specific, not generic)
   - Para 2: Your most relevant experience mapped to their needs (2-3 concrete examples)
   - Para 3: What you'd bring and a forward-looking close (1-2 sentences)
4. Tone: Professional but human. Write like a smart person talking to another smart person.
5. Length: 150-250 words total. Hiring managers skim.
6. No lies. Only reference experience and skills from the provided background.
7. Return ONLY the cover letter text. No greeting line, no sign-off. Just the 3 paragraphs."""


def build_cover_letter_prompt(job: dict, job_profile: dict, career_profile: str) -> str:
    description = job.get('description_full') or job.get('description_snippet') or '(not available)'
    desc_truncated = description[:6000] + '...' if len(description) > 6000 else description
    reasoning = job.get('reference_scores', {}).get('resume_fit_reasoning', '(no reasoning available)')

    return f"""Generate a cover letter for this application:

**Role:** {job['title']} at {job['company_name']}

**Job Description:**
{desc_truncated}

**Why this is a good fit (from resume match):**
{reasoning}

**Candidate Background:**
{career_profile[:3000]}"""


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


def run_cover_letters_for_model(
    model_name: str,
    jobs: list,
    job_profile: dict,
    career_profile: str,
) -> dict:
    """Run cover letter generation for all jobs with a single model."""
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

        user_prompt = build_cover_letter_prompt(job, job_profile, career_profile)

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
                'cover_letter': result.content,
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
                'cover_letter': f"ERROR: {e}",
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
    """Save results to benchmarks/results/cover_letter_{model_name}.json."""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    path = os.path.join(RESULTS_DIR, f'cover_letter_{model_name}.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    print(f"\n  Saved: {path}")


def main():
    parser = argparse.ArgumentParser(
        description='Run cover-letter generation benchmark across LLM providers.'
    )
    parser.add_argument(
        '--models', required=True,
        help='Comma-separated list of model names (e.g. claude-opus,gemini-flash)'
    )
    parser.add_argument(
        '--count', type=int, default=10,
        help='Number of top-scoring jobs to generate cover letters for (default: 10)'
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
    career_profile = data.get('career_profile', '')
    jobs = select_jobs(data, args.count)
    print(f"Selected {len(jobs)} jobs (sorted by reference score, descending)")

    if not career_profile:
        print("WARNING: No career profile found in benchmark data. Cover letters may be generic.")

    # Run each model
    for model_name in model_names:
        try:
            output = run_cover_letters_for_model(model_name, jobs, job_profile, career_profile)
            save_results(output, model_name)
        except Exception as e:
            print(f"\nERROR running model {model_name}: {e}")
            continue

    print("\nDone.")


if __name__ == '__main__':
    main()

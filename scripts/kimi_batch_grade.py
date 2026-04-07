#!/usr/bin/env python3
"""Async batch Kimi grading — runs N concurrent single-job grade calls with retry."""

import sys
sys.stdout.reconfigure(encoding='utf-8')

import os
import json
import asyncio
import time
from collections import Counter
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from dotenv import load_dotenv
load_dotenv()

from src.storage.supabase_client import SupabaseClient
from scripts.jd_grade_helper import (
    _build_single_grade_prompt,
    _extract_json_from_response,
    _validate_and_upsert_single,
    normalize_jd_requirements,
)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
CONCURRENCY = 5          # max parallel Kimi calls
THINKING = True
MAX_TOKENS = 16384
MODEL_TAG = 'kimi'
MAX_RETRIES = 3
RETRY_BASE_DELAY = 10    # seconds — exponential backoff base


def _read_candidate_inputs():
    root = os.path.join(os.path.dirname(__file__), '..')
    with open(os.path.join(root, 'career profile.md'), encoding='utf-8') as f:
        career_profile = f.read()
    with open(os.path.join(root, 'prompts', 'candidate_preferences.md'), encoding='utf-8') as f:
        candidate_preferences = f.read()
    return career_profile, candidate_preferences


async def _call_kimi_async(client, prompt, retries=MAX_RETRIES):
    """Async Kimi call with retry on 429/5xx. Returns (answer, reasoning, finish_reason)."""
    model = os.environ.get('KIMI_MODEL', 'moonshotai/kimi-k2.5')
    last_exc = None

    for attempt in range(retries + 1):
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=[{'role': 'user', 'content': prompt}],
                temperature=1.0 if THINKING else 0.7,
                top_p=0.95,
                max_tokens=MAX_TOKENS,
                extra_body={'chat_template_kwargs': {'thinking': THINKING}},
            )
            choice = response.choices[0]
            answer = choice.message.content or ''
            if isinstance(answer, list):
                answer = ''.join(
                    part.get('text', '') if isinstance(part, dict) else str(part)
                    for part in answer
                )
            finish_reason = getattr(choice, 'finish_reason', None)
            reasoning = None
            model_extra = getattr(choice.message, 'model_extra', None)
            if isinstance(model_extra, dict):
                reasoning = model_extra.get('reasoning_content')
            return answer, reasoning, finish_reason

        except Exception as exc:
            last_exc = exc
            err_name = type(exc).__name__
            is_retryable = 'RateLimit' in err_name or '429' in str(exc) or '5' == str(getattr(exc, 'status_code', ''))[:1] or '504' in str(exc) or '502' in str(exc) or '503' in str(exc) or 'InternalServerError' in err_name

            if is_retryable and attempt < retries:
                delay = RETRY_BASE_DELAY * (2 ** attempt)
                print(f"    retry {attempt+1}/{retries} in {delay}s ({err_name})")
                await asyncio.sleep(delay)
            else:
                raise


async def grade_one_job(sem, client, db, job, career_profile, candidate_preferences, results):
    """Grade a single job under the semaphore."""
    job_id = job['id']
    label = f"{job['company_name']} — {job['title']}"

    async with sem:
        start = time.time()
        try:
            prompt = _build_single_grade_prompt(job, career_profile, candidate_preferences)
            answer, _reasoning, finish_reason = await _call_kimi_async(client, prompt)
            elapsed = time.time() - start

            if finish_reason == 'length':
                results.append({
                    'job_id': job_id, 'label': label, 'status': 'truncated',
                    'error': 'finish_reason=length', 'elapsed': elapsed,
                })
                print(f"  TRUNCATED | {elapsed:5.1f}s | {label}")
                return

            data = _extract_json_from_response(answer)
            outcome = _validate_and_upsert_single(db, job_id, MODEL_TAG, data)

            results.append({
                'job_id': job_id, 'label': label, 'status': 'ok',
                'coverage': outcome['coverage'],
                'industry_fit': outcome['industry_fit'],
                'strong': outcome['strong'], 'match': outcome['match'],
                'partial': outcome['partial'], 'gap': outcome['gap'],
                'elapsed': elapsed,
            })
            print(f"  OK {outcome['coverage']:3d}% {outcome['industry_fit']:8s} | {elapsed:5.1f}s | {label}")

        except Exception as exc:
            elapsed = time.time() - start
            error_msg = f"{type(exc).__name__}: {str(exc)[:200]}"
            results.append({
                'job_id': job_id, 'label': label, 'status': 'error',
                'error': error_msg, 'elapsed': elapsed,
            })
            print(f"  FAIL | {elapsed:5.1f}s | {label} | {error_msg}")


async def main():
    import argparse
    parser = argparse.ArgumentParser(description='Batch Kimi JD grading')
    parser.add_argument('--limit', type=int, default=50, help='Number of jobs to grade')
    parser.add_argument('--concurrency', type=int, default=CONCURRENCY, help='Max parallel calls')
    parser.add_argument('--location', type=str, default='sf,ny', help='Location filter (sf,ny,seattle,all)')
    args = parser.parse_args()

    db = SupabaseClient()

    # Build location filter
    loc_filters = []
    locs = [l.strip().lower() for l in args.location.split(',')]
    for loc in locs:
        if loc in ('sf', 'san francisco'):
            loc_filters.extend(['location.ilike.%san francisco%', 'location.ilike.%sf%', 'location.ilike.%bay area%'])
        elif loc in ('ny', 'new york', 'nyc'):
            loc_filters.extend(['location.ilike.%new york%', 'location.ilike.%nyc%'])
        elif loc == 'seattle':
            loc_filters.extend(['location.ilike.%seattle%'])
        elif loc == 'all':
            loc_filters = []
            break

    # Fetch jobs with jd_requirements
    query = db.client.table('jobs').select(
        'id, title, company_name, location, description_full, jd_requirements'
    ).not_.is_('jd_requirements', 'null').not_.is_('description_full', 'null')

    if loc_filters:
        query = query.or_(','.join(loc_filters))

    jobs_raw = query.order('created_at', desc=True).limit(500).execute().data

    # Filter to those with valid requirements
    jobs_with_reqs = []
    for j in jobs_raw:
        reqs = normalize_jd_requirements(j.get('jd_requirements'))
        if reqs and len(reqs) >= 3:
            j['jd_requirements'] = reqs
            jobs_with_reqs.append(j)

    # Exclude already-scored by kimi
    job_ids = [j['id'] for j in jobs_with_reqs]
    kimi_scored = set()
    for i in range(0, len(job_ids), 20):
        batch = job_ids[i:i+20]
        scored = db.client.table('requirement_matches').select('job_id').eq('model', 'kimi').in_('job_id', batch).execute().data
        kimi_scored.update(s['job_id'] for s in scored)

    unscored = [j for j in jobs_with_reqs if j['id'] not in kimi_scored]

    target = unscored[:args.limit]

    print(f"=== Kimi Batch Grade ===")
    print(f"Location filter: {args.location}")
    print(f"Jobs with reqs: {len(jobs_with_reqs)} | Already scored: {len(kimi_scored)} | Unscored: {len(unscored)}")
    print(f"Grading: {len(target)} jobs | Concurrency: {args.concurrency}")
    print(f"Retry: up to {MAX_RETRIES}x with {RETRY_BASE_DELAY}s base backoff")
    print()

    if not target:
        print("No jobs to grade.")
        return

    # Read candidate inputs once
    career_profile, candidate_preferences = _read_candidate_inputs()

    # Create async OpenAI client
    from openai import AsyncOpenAI
    api_key = os.environ.get('KIMI_API_KEY')
    base_url = os.environ.get('KIMI_BASE_URL', 'https://integrate.api.nvidia.com/v1')
    base_url = base_url.replace('/chat/completions', '').rstrip('/')
    client = AsyncOpenAI(api_key=api_key, base_url=base_url)

    sem = asyncio.Semaphore(args.concurrency)
    results = []
    wall_start = time.time()

    tasks = [
        grade_one_job(sem, client, db, job, career_profile, candidate_preferences, results)
        for job in target
    ]
    await asyncio.gather(*tasks)

    wall_time = time.time() - wall_start

    # Summary
    ok = [r for r in results if r['status'] == 'ok']
    failed = [r for r in results if r['status'] == 'error']
    truncated = [r for r in results if r['status'] == 'truncated']

    print(f"\n{'='*60}")
    print(f"DONE in {wall_time:.0f}s ({wall_time/60:.1f}min)")
    print(f"  OK: {len(ok)} | Failed: {len(failed)} | Truncated: {len(truncated)}")

    if ok:
        coverages = [r['coverage'] for r in ok]
        fits = Counter(r['industry_fit'] for r in ok)
        avg_time = sum(r['elapsed'] for r in ok) / len(ok)
        print(f"\n  Coverage: min={min(coverages)}% max={max(coverages)}% avg={sum(coverages)/len(coverages):.0f}%")
        print(f"  Industry fit: {dict(fits)}")
        print(f"  Avg call time: {avg_time:.1f}s")

    if failed:
        print(f"\n  FAILURES:")
        for f in failed:
            print(f"    {f['label']}: {f['error']}")

    if truncated:
        print(f"\n  TRUNCATED:")
        for t in truncated:
            print(f"    {t['label']}")

    # Save detailed results
    outfile = os.path.join(os.path.dirname(__file__), '..', '_kimi_batch_results.json')
    with open(outfile, 'w', encoding='utf-8') as fp:
        json.dump(results, fp, indent=2, ensure_ascii=False)
    print(f"\n  Detailed results saved to {outfile}")


if __name__ == '__main__':
    asyncio.run(main())

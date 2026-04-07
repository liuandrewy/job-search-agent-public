#!/usr/bin/env python3
"""Async batch Kimi judge — blind review of high-coverage jobs."""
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

from src.storage.supabase_client import get_client
from scripts.jd_grade_helper import (
    _read_candidate_inputs,
    _extract_json_from_response,
)
from src.utils.gradeable import apply_gradeable_filters


MODEL_TAG = 'kimi'
PAGE_SIZE = 1000
IN_CHUNK_SIZE = 200  # Smaller chunks for .in_() filters to avoid PostgREST URL limits
DEFAULT_CONCURRENCY = 1
INDUSTRY_ADJ = {'strong': 0, 'moderate': 0, 'weak': 0}
CHECKPOINT_FILE = os.path.join(os.path.dirname(__file__), '..', '_kimi_judge_checkpoint.json')

VALID_VERDICTS = {'strong_fit', 'good_fit', 'marginal', 'poor_fit'}
VALID_CONFIDENCE = {'high', 'medium', 'low'}
VALID_INDUSTRY_FIT = {'strong', 'moderate', 'weak'}

_BLIND_JOB_FIELDS = ('title', 'company_name', 'location', 'description_full')

THINKING = True
MAX_TOKENS = 8192


def _iter_chunks(items, size):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _build_location_terms(location_filter):
    terms = []
    locs = [loc.strip().lower() for loc in (location_filter or 'all').split(',')]
    for loc in locs:
        if loc in ('sf', 'san francisco'):
            terms.extend(['san francisco', 'sf', 'bay area'])
        elif loc in ('ny', 'new york', 'nyc'):
            terms.extend(['new york', 'nyc'])
        elif loc == 'seattle':
            terms.extend(['seattle'])
        elif loc == 'all':
            return []
    return terms


def _location_matches(location, terms):
    if not terms:
        return True
    haystack = (location or '').lower()
    return any(term in haystack for term in terms)


def compute_coverage_from_row(row):
    """Compute adjusted coverage from one requirement_matches row."""
    strong = int(row.get('strong_match_count') or 0)
    match = int(row.get('match_count') or 0)
    partial = int(row.get('partial_count') or 0)
    gap = int(row.get('gap_count') or 0)

    total = strong + match + partial + gap
    if total <= 0:
        return None

    raw = (strong * 1.0 + match * 0.75 + partial * 0.4) / total * 100
    industry_adj = INDUSTRY_ADJ.get(row.get('industry_fit'), 0)
    return max(0, min(100, round(raw + industry_adj)))


def _build_judge_prompt(job, career_profile, candidate_preferences, coverage=None):
    """Build blind judge prompt using only _BLIND_JOB_FIELDS."""
    job_blind = {field: job.get(field) for field in _BLIND_JOB_FIELDS}
    title = job_blind.get('title') or 'Not specified'
    company = job_blind.get('company_name') or 'Not specified'
    location = job_blind.get('location') or 'Not specified'
    description = job_blind.get('description_full') or ''
    cov = coverage if coverage is not None else 50

    return f"""================================================================
BLIND JUDGE REVIEW - {title} at {company}
================================================================

You are a senior recruiter and hiring committee member reviewing whether a
candidate is genuinely a good fit for this role. You have screened thousands
of resumes. You are skeptical by default - your job is to find the REAL
signal, not to be encouraging.

You have NOT seen any prior scoring. You are forming your own independent
opinion from the raw materials: the candidate's resume, their preferences,
and the full job description.

Read the resume and JD carefully. Then answer:

1. KEY REQUIREMENTS: What are the 5-7 most important requirements for this
   role? (Not every bullet - the ones a hiring manager actually screens on.)

2. REQUIREMENT GAPS: Which of those key requirements does the candidate NOT
   clearly satisfy? Be specific about what's missing.

3. NARRATIVE FIT: Does this person's career story make sense for this role?
   Would a hiring manager see a coherent thread, or would they wonder "why
   is this person applying here?"

4. HIRING MANAGER REACTION: You're the VP who posted this role. You see this
   resume in your stack. What's your 5-second gut reaction? Be honest.

5. INDUSTRY FIT: Does the candidate have relevant domain experience?
   Rules: Candidate's industries are logistics/trucking and management
   consulting ONLY. "AI-native" is not an industry. "Both use AI" is not
   overlap. Same broad sector = strong. Adjacent with clear connection =
   moderate. No overlap = weak.

6. STRONGEST SIGNAL: What's the single best thing about this candidate for
   this role?

7. RED FLAG: What's the single biggest concern?

8. VERDICT: One of: strong_fit, good_fit, marginal, poor_fit

9. ADJUSTED COVERAGE: Your estimate of what % of this role's core
   requirements the candidate genuinely covers (0-100). Be honest - a 70
   from you should mean "this person can actually do most of this job."

10. ONE LINER: A single sentence a recruiter would write in their notes
    after reviewing this application.

CRITICAL: Return EXACTLY ONE JSON object. No markdown code fences, no
commentary before or after, no explanation text. The response must start
with {{ and end with }}.

For enum fields, use EXACTLY one of the listed values (not the pipe-
separated string):
- verdict: "strong_fit", "good_fit", "marginal", or "poor_fit"
- confidence: "high", "medium", or "low"
- industry_fit: "strong", "moderate", or "weak"
- importance: "critical", "important", or "nice_to_have"
- severity: "blocker", "significant", or "minor"

Expected JSON shape:
{{
  "key_requirements": [
    {{"text": "5+ years in strategy and operations", "importance": "critical"}}
  ],
  "requirement_gaps": [
    {{"text": "Fintech domain experience", "severity": "blocker", "detail": "No payments/fintech background"}}
  ],
  "narrative_fit": "Career story reads as...",
  "hiring_manager_reaction": "First impression is...",
  "industry_fit": "weak",
  "industry_reasoning": "No overlap between logistics/consulting and fintech",
  "strongest_signal": "Cross-functional operator with board-level experience",
  "red_flag": "No domain experience in this vertical",
  "adjusted_coverage": 55,
  "verdict": "marginal",
  "confidence": "high",
  "one_liner": "Strong operator profile but wrong domain - would need convincing cover letter"
}}

RESUME
------
{career_profile}

PREFERENCES
-----------
{candidate_preferences}

JOB
---
{title} at {company} - {location}

{description}
================================================================--{cov}"""


def _validate_judge_response(data):
    """Validate judge JSON output and return a list of error messages."""
    errors = []

    if not isinstance(data, dict):
        return ['response is not a JSON object']

    for field in ('narrative_fit', 'hiring_manager_reaction', 'one_liner'):
        value = data.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"'{field}' must be a non-empty string")

    verdict = data.get('verdict')
    if verdict not in VALID_VERDICTS:
        errors.append(f"'verdict' must be one of {VALID_VERDICTS}, got: {verdict}")

    confidence = data.get('confidence')
    if confidence not in VALID_CONFIDENCE:
        errors.append(f"'confidence' must be one of {VALID_CONFIDENCE}, got: {confidence}")

    industry_fit = data.get('industry_fit')
    if industry_fit is not None and industry_fit not in VALID_INDUSTRY_FIT:
        errors.append(f"'industry_fit' must be one of {VALID_INDUSTRY_FIT}, got: {industry_fit}")

    coverage = data.get('adjusted_coverage')
    if not isinstance(coverage, int) or isinstance(coverage, bool) or coverage < 0 or coverage > 100:
        errors.append(f"'adjusted_coverage' must be int 0-100, got: {coverage}")

    for field in ('key_requirements', 'requirement_gaps'):
        value = data.get(field)
        if value is not None and not isinstance(value, list):
            errors.append(f"'{field}' must be an array or null")
            continue
        if isinstance(value, list):
            for i, item in enumerate(value):
                if not isinstance(item, dict):
                    errors.append(f"'{field}[{i}]' must be an object")

    return errors


def _upsert_judge_review(db, job_id, model, data, thinking_trace=None):
    """Upsert one judge review row. Returns (verdict, adjusted_coverage)."""
    trace = None
    if thinking_trace is not None:
        trace = thinking_trace if isinstance(thinking_trace, str) else str(thinking_trace)
        trace = trace[:10000]

    payload = {
        'job_id': job_id,
        'model': model,
        'verdict': data['verdict'],
        'confidence': data['confidence'],
        'adjusted_coverage': data['adjusted_coverage'],
        'narrative_fit': data['narrative_fit'],
        'hiring_manager_reaction': data['hiring_manager_reaction'],
        'strongest_signal': data.get('strongest_signal'),
        'red_flag': data.get('red_flag'),
        'one_liner': data['one_liner'],
        'key_requirements': data.get('key_requirements') or [],
        'requirement_gaps': data.get('requirement_gaps') or [],
        'industry_fit': data.get('industry_fit'),
        'industry_reasoning': data.get('industry_reasoning'),
        'thinking_trace': trace,
        'scored_at': datetime.now(timezone.utc).isoformat(),
    }

    db.table('judge_reviews').upsert(payload, on_conflict='job_id,model').execute()
    return payload['verdict'], payload['adjusted_coverage']


def _fetch_unscored_eligible_jobs(db, location_filter=None):
    """Fetch all gradeable jobs that have NOT been judged yet."""
    # Collect all job_ids already judged
    judged_ids = set()
    offset = 0
    while True:
        page = db.table('judge_reviews').select('job_id').range(
            offset, offset + PAGE_SIZE - 1
        ).execute()
        rows = page.data or []
        if not rows:
            break
        judged_ids.update(row['job_id'] for row in rows if row.get('job_id'))
        if len(rows) < PAGE_SIZE:
            break
        offset += PAGE_SIZE

    # Fetch jobs using canonical gradeable filter
    location_terms = _build_location_terms(location_filter)
    eligible = []
    offset = 0
    while True:
        query = db.table('jobs').select('id, location, resume_fit_score')
        query = apply_gradeable_filters(query)
        page = query.range(offset, offset + PAGE_SIZE - 1).execute()
        rows = page.data or []
        if not rows:
            break
        for row in rows:
            job_id = row.get('id')
            if not job_id or job_id in judged_ids:
                continue
            if not _location_matches(row.get('location'), location_terms):
                continue
            # Use resume_fit_score as a rough proxy for sorting (higher = better)
            score = int(row.get('resume_fit_score') or 0)
            eligible.append((job_id, score, 'unscored'))
        if len(rows) < PAGE_SIZE:
            break
        offset += PAGE_SIZE

    # Sort by resume_fit_score descending (best candidates first)
    return sorted(eligible, key=lambda item: -item[1])


def _fetch_eligible_jobs_rpc(db, min_coverage, location_filter=None):
    """Fetch eligible jobs via server-side RPC (single query, no full-table scans)."""
    location_terms = _build_location_terms(location_filter)

    params = {'p_min_coverage': min_coverage}
    if location_terms:
        params['p_location_terms'] = location_terms

    result = db.rpc('eligible_judge_candidates', params).execute()
    if not result.data:
        return []

    return sorted(
        [
            (row['job_id'], int(row['coverage']) if row.get('coverage') is not None else 0, row.get('model') or 'none')
            for row in result.data
        ],
        key=lambda item: -item[1],
    )


def _fetch_eligible_jobs_paginated(db, min_coverage, location_filter=None):
    """Fallback: fetch eligible jobs via paginated client-side scans.

    When min_coverage > 0, only jobs with a requirement_matches row meeting
    the threshold are included.  When min_coverage == 0, ALL eligible jobs
    are included regardless of whether they have requirement_matches rows.
    """
    # Step 1: Build best-coverage map from requirement_matches
    best_coverage = {}  # job_id -> (coverage, model)
    all_scored = []
    offset = 0
    while True:
        page = db.table('requirement_matches').select(
            'job_id, model, strong_match_count, match_count, partial_count, gap_count, industry_fit'
        ).range(offset, offset + PAGE_SIZE - 1).execute()
        rows = page.data or []
        if not rows:
            break
        all_scored.extend(rows)
        if len(rows) < PAGE_SIZE:
            break
        offset += PAGE_SIZE

    for row in all_scored:
        job_id = row.get('job_id')
        if not job_id:
            continue
        coverage = compute_coverage_from_row(row)
        if coverage is None:
            continue
        existing = best_coverage.get(job_id)
        if existing is None or coverage > existing[0]:
            best_coverage[job_id] = (coverage, row.get('model') or 'unknown')

    # Step 2: Collect already-judged job IDs
    judged_ids = set()
    offset = 0
    while True:
        page = db.table('judge_reviews').select('job_id').range(
            offset, offset + PAGE_SIZE - 1
        ).execute()
        rows = page.data or []
        if not rows:
            break
        judged_ids.update(row['job_id'] for row in rows if row.get('job_id'))
        if len(rows) < PAGE_SIZE:
            break
        offset += PAGE_SIZE

    # Step 3: Scan the jobs table directly for eligible candidates
    location_terms = _build_location_terms(location_filter)
    eligible = []
    offset = 0
    while True:
        query = db.table('jobs').select('id, location')
        query = apply_gradeable_filters(query)
        page = query.range(offset, offset + PAGE_SIZE - 1).execute()
        rows = page.data or []
        if not rows:
            break
        for row in rows:
            job_id = row.get('id')
            if not job_id or job_id in judged_ids:
                continue
            if not _location_matches(row.get('location'), location_terms):
                continue
            cov_entry = best_coverage.get(job_id)
            if min_coverage > 0:
                # Require a requirement_matches row meeting the threshold
                if cov_entry is None or cov_entry[0] < min_coverage:
                    continue
            coverage = cov_entry[0] if cov_entry else 0
            model = cov_entry[1] if cov_entry else 'none'
            eligible.append((job_id, coverage, model))
        if len(rows) < PAGE_SIZE:
            break
        offset += PAGE_SIZE

    return sorted(eligible, key=lambda item: -item[1])


def _fetch_eligible_jobs(db, min_coverage, location_filter=None):
    """Fetch jobs eligible for judging. Uses server-side RPC with client-side fallback."""
    try:
        result = _fetch_eligible_jobs_rpc(db, min_coverage, location_filter)
        print(f"  (used server-side RPC, {len(result)} candidates)")
        return result
    except Exception as exc:
        print(f"  RPC eligible_judge_candidates failed, falling back to paginated scan: {exc}")
        return _fetch_eligible_jobs_paginated(db, min_coverage, location_filter)


async def _call_kimi_async(client, prompt, thinking, max_tokens, timeout=300):
    """Async Kimi call. Returns (answer, reasoning, finish_reason)."""
    model = os.environ.get('KIMI_MODEL', 'moonshotai/kimi-k2.5')
    response = await asyncio.wait_for(
        client.chat.completions.create(
            model=model,
            messages=[{'role': 'user', 'content': prompt}],
            temperature=1.0 if thinking else 0.7,
            top_p=0.95,
            max_tokens=max_tokens,
            extra_body={'chat_template_kwargs': {'thinking': thinking}},
        ),
        timeout=timeout,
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


def _is_retryable(exc):
    """Retry on rate limit, server errors, timeout, and connection errors."""
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return True
    msg = str(exc).lower()
    return any(term in msg for term in ('429', '500', '501', '502', '503', '504', 'timeout', 'connection'))


async def judge_one_job(sem, client, db, job, career_profile, candidate_preferences, sonnet_coverage, results):
    """Judge one job with retry and truncation handling."""
    job_id = job['id']
    label = f"{job['company_name']} - {job['title']}"
    max_retries = 2

    async with sem:
        for attempt in range(max_retries + 1):
            start = time.time()
            try:
                prompt = _build_judge_prompt(job, career_profile, candidate_preferences, coverage=sonnet_coverage)
                answer, reasoning, finish_reason = await asyncio.wait_for(
                    _call_kimi_async(
                        client,
                        prompt,
                        thinking=THINKING,
                        max_tokens=MAX_TOKENS,
                    ),
                    timeout=300,
                )
                elapsed = time.time() - start

                if finish_reason == 'length':
                    results.append({
                        'job_id': job_id,
                        'label': label,
                        'status': 'truncated',
                        'error': 'finish_reason=length',
                        'elapsed': elapsed,
                        'sonnet_coverage': sonnet_coverage,
                    })
                    print(f"  TRUNCATED | {elapsed:5.1f}s | {label}")
                    return

                data = _extract_json_from_response(answer)
                validation_errors = _validate_judge_response(data)
                if validation_errors:
                    raise ValueError(f"Validation: {'; '.join(validation_errors)}")

                verdict, judge_coverage = _upsert_judge_review(
                    db,
                    job_id,
                    MODEL_TAG,
                    data,
                    thinking_trace=reasoning,
                )

                results.append({
                    'job_id': job_id,
                    'label': label,
                    'status': 'ok',
                    'verdict': verdict,
                    'judge_coverage': judge_coverage,
                    'sonnet_coverage': sonnet_coverage,
                    'confidence': data['confidence'],
                    'elapsed': elapsed,
                })

                verdict_short = verdict.replace('_', ' ')
                print(
                    f"  OK {verdict_short:10s} {judge_coverage:3d}% {data['confidence']:4s} | "
                    f"{elapsed:5.1f}s | {label}"
                )
                return

            except Exception as exc:
                elapsed = time.time() - start
                if attempt < max_retries and _is_retryable(exc):
                    wait = 2 ** (attempt + 1)
                    print(
                        f"  RETRY {attempt + 1}/{max_retries} | {elapsed:5.1f}s | "
                        f"{label} | waiting {wait}s"
                    )
                    await asyncio.sleep(wait)
                    continue

                error_msg = f"{type(exc).__name__}: {str(exc)[:200]}"
                results.append({
                    'job_id': job_id,
                    'label': label,
                    'status': 'error',
                    'error': error_msg,
                    'elapsed': elapsed,
                    'sonnet_coverage': sonnet_coverage,
                })
                print(f"  FAIL | {elapsed:5.1f}s | {label} | {error_msg}")
                return


def _fetch_jobs_for_ids(db, ranked_jobs):
    """Fetch full job rows for ranked job ids while preserving rank order."""
    if not ranked_jobs:
        return []

    ranked_by_id = {job_id: (coverage, model) for job_id, coverage, model in ranked_jobs}
    job_ids = [job_id for job_id, _, _ in ranked_jobs]

    rows = []
    for chunk in _iter_chunks(job_ids, IN_CHUNK_SIZE):
        page = db.table('jobs').select(
            'id, title, company_name, location, description_full'
        ).in_('id', chunk).execute()
        rows.extend(page.data or [])

    jobs_by_id = {row['id']: row for row in rows if row.get('id')}

    ordered = []
    for job_id, coverage, model in ranked_jobs:
        row = jobs_by_id.get(job_id)
        if not row:
            continue
        if not row.get('description_full'):
            continue
        row = dict(row)
        row['sonnet_coverage'] = coverage
        row['grader_model'] = model
        ordered.append(row)

    return ordered


def _load_checkpoint():
    """Load checkpoint file if it exists."""
    if os.path.exists(CHECKPOINT_FILE):
        with open(CHECKPOINT_FILE, 'r', encoding='utf-8') as fp:
            return json.load(fp)
    return None


def _save_checkpoint(state):
    """Save checkpoint after each job."""
    with open(CHECKPOINT_FILE, 'w', encoding='utf-8') as fp:
        json.dump(state, fp, indent=2, ensure_ascii=False)


def _print_summary(results, wall_time):
    """Print final summary of judge results."""
    ok = [r for r in results if r['status'] == 'ok']
    failed = [r for r in results if r['status'] == 'error']
    truncated = [r for r in results if r['status'] == 'truncated']

    print('\n=== JUDGE COMPLETE ===')
    print(f"Done in {wall_time:.0f}s ({wall_time / 60:.1f}min)")
    print(f"  OK: {len(ok)} | Failed: {len(failed)} | Truncated: {len(truncated)}")

    if ok:
        avg_elapsed = sum(r['elapsed'] for r in ok) / len(ok)
        print(f"  Avg time per job: {avg_elapsed:.1f}s")

        verdict_counts = Counter(r['verdict'] for r in ok)
        print('\nVerdict distribution:')
        for verdict in ('strong_fit', 'good_fit', 'marginal', 'poor_fit'):
            if verdict in verdict_counts:
                print(f"  {verdict}: {verdict_counts[verdict]}")

        paired = [
            r for r in ok
            if isinstance(r.get('judge_coverage'), int) and isinstance(r.get('sonnet_coverage'), int)
        ]
        if paired:
            avg_grader = round(sum(r['sonnet_coverage'] for r in paired) / len(paired))
            avg_judge = round(sum(r['judge_coverage'] for r in paired) / len(paired))
            avg_delta = round(sum((r['judge_coverage'] - r['sonnet_coverage']) for r in paired) / len(paired))

            print('\nCoverage comparison (grader vs judge):')
            print(f"  Avg grader coverage: {avg_grader}%")
            print(f"  Avg judge coverage:  {avg_judge}%")
            print(f"  Avg delta: {avg_delta:+d}%")

            downgrades = sorted(
                (
                    (r['judge_coverage'] - r['sonnet_coverage'], r)
                    for r in paired
                    if (r['judge_coverage'] - r['sonnet_coverage']) < 0
                ),
                key=lambda item: item[0],
            )
            print('\nBiggest downgrades:')
            if downgrades:
                for delta, row in downgrades[:5]:
                    print(
                        f"  {row['label']}: grader {row['sonnet_coverage']}% -> "
                        f"judge {row['judge_coverage']}% ({delta:+d}%)"
                    )
            else:
                print('  None')

    if failed:
        print('\nFailed jobs:')
        for r in failed:
            print(f"  {r['label']}: {r.get('error', 'unknown')}")


def _cleanup_stale_judge_files():
    """Remove leftover temp files from previous judge runs (not checkpoint if resuming)."""
    results_file = os.path.join(os.path.dirname(__file__), '..', '_kimi_judge_results.json')
    if os.path.exists(results_file):
        os.remove(results_file)
        print(f'Cleaned up stale: _kimi_judge_results.json')


async def main():
    import argparse

    parser = argparse.ArgumentParser(description='Batch blind Kimi judging for high-coverage jobs')
    parser.add_argument('--min-coverage', type=int, default=0, help='Minimum grader coverage to include (ignored with --unscored)')
    parser.add_argument('--limit', type=int, default=None, help='Maximum jobs to judge (default: all eligible)')
    parser.add_argument('--unscored', action='store_true', help='Judge jobs with no coverage score (passes title+dupe filters only)')
    parser.add_argument('--concurrency', type=int, default=DEFAULT_CONCURRENCY, help='Max parallel calls')
    parser.add_argument('--location', type=str, default='all', help='Location filter (sf,ny,seattle,all)')
    parser.add_argument(
        '--thinking',
        action=argparse.BooleanOptionalAction,
        default=True,
        help='Enable/disable thinking mode (default: on)',
    )
    parser.add_argument('--max-tokens', type=int, default=8192, help='Max response tokens (default: 8192)')
    parser.add_argument('--delay', type=float, default=0, help='Delay in seconds between sequential jobs (default: 0)')
    parser.add_argument('--dry-run', action='store_true', help='Print first prompt and exit')
    parser.add_argument('--resume', action='store_true', help='Resume from checkpoint file')
    args = parser.parse_args()

    if not args.resume:
        _cleanup_stale_judge_files()

    global THINKING, MAX_TOKENS
    THINKING = args.thinking
    MAX_TOKENS = args.max_tokens

    db = get_client()

    sequential = args.concurrency == 1 or args.delay > 0

    print('=== Kimi Judge ===')
    mode_label = 'unscored' if args.unscored else f'min_coverage={args.min_coverage}'
    print(
        f"Filter: {mode_label} | Limit: {args.limit or 'all'} | "
        f"Location: {args.location} | Mode: {'sequential' if sequential else f'concurrent({args.concurrency})'}"
    )
    print(f"Thinking: {args.thinking} | Max tokens: {args.max_tokens} | Delay: {args.delay}s")
    print()

    # Load checkpoint if resuming
    checkpoint = None
    completed_ids = set()
    prior_results = []
    if args.resume:
        checkpoint = _load_checkpoint()
        if checkpoint:
            completed_ids = set(checkpoint.get('completed_ids', []))
            prior_results = checkpoint.get('results', [])
            print(f"Resuming from checkpoint: {len(completed_ids)} jobs already done")
        else:
            print("No checkpoint file found, starting fresh")

    if args.unscored:
        eligible_ranked = _fetch_unscored_eligible_jobs(db, location_filter=args.location)
    else:
        eligible_ranked = _fetch_eligible_jobs(db, args.min_coverage, location_filter=args.location)
    if not eligible_ranked:
        print('No eligible jobs found.')
        return

    selected_ranked = eligible_ranked[:args.limit] if args.limit else eligible_ranked
    jobs = _fetch_jobs_for_ids(db, selected_ranked)

    # Skip already-completed jobs from checkpoint
    if completed_ids:
        before = len(jobs)
        jobs = [j for j in jobs if j['id'] not in completed_ids]
        print(f"After checkpoint filter: {before} -> {len(jobs)} remaining")

    print(f"Eligible jobs: {len(eligible_ranked)} | Selected: {len(selected_ranked)} | To judge: {len(jobs)}")
    if not jobs:
        print('No jobs to judge.')
        if prior_results:
            _print_summary(prior_results, 0)
        return

    career_profile, candidate_preferences = _read_candidate_inputs()

    if args.dry_run:
        print('\n=== DRY RUN: FIRST PROMPT ===\n')
        print(_build_judge_prompt(jobs[0], career_profile, candidate_preferences, coverage=jobs[0].get('sonnet_coverage', 0)))
        return

    import httpx
    from openai import AsyncOpenAI

    api_key = os.environ.get('KIMI_JUDGE_API_KEY') or os.environ.get('KIMI_API_KEY')
    if not api_key:
        raise RuntimeError('KIMI_JUDGE_API_KEY (or KIMI_API_KEY) not set in environment')
    base_url = os.environ.get('KIMI_BASE_URL', 'https://integrate.api.nvidia.com/v1')
    base_url = base_url.replace('/chat/completions', '').rstrip('/')
    client = AsyncOpenAI(
        api_key=api_key,
        base_url=base_url,
        timeout=httpx.Timeout(300.0, connect=30.0, read=180.0),
    )

    results = list(prior_results)
    wall_start = time.time()

    if sequential:
        # Sequential mode with delay and per-job checkpointing
        sem = asyncio.Semaphore(1)
        for i, job in enumerate(jobs):
            job_start = time.time()
            print(f"\n[{i + 1 + len(completed_ids)}/{len(jobs) + len(completed_ids)}] {job['company_name']} - {job['title']} (coverage: {job['sonnet_coverage']}%)")

            job_results = []
            await judge_one_job(
                sem, client, db, job,
                career_profile, candidate_preferences,
                job['sonnet_coverage'], job_results,
            )
            results.extend(job_results)
            completed_ids.add(job['id'])

            # Save checkpoint after every job
            elapsed_total = time.time() - wall_start
            ok_so_far = [r for r in results if r['status'] == 'ok']
            _save_checkpoint({
                'started_at': datetime.now(timezone.utc).isoformat(),
                'completed_ids': list(completed_ids),
                'results': results,
                'total_elapsed': elapsed_total,
                'jobs_done': len(completed_ids),
                'avg_time_per_job': elapsed_total / len(completed_ids) if completed_ids else 0,
                'ok_count': len(ok_so_far),
                'error_count': len([r for r in results if r['status'] == 'error']),
            })

            job_elapsed = time.time() - job_start
            remaining = len(jobs) - (i + 1)
            if remaining > 0:
                avg_per_job = elapsed_total / (i + 1)
                eta_min = (remaining * avg_per_job) / 60
                print(f"  Job time: {job_elapsed:.1f}s | ETA: {eta_min:.0f}min ({remaining} remaining)")

            if args.delay > 0 and i < len(jobs) - 1:
                await asyncio.sleep(args.delay)
    else:
        # Concurrent mode (original behavior)
        sem = asyncio.Semaphore(args.concurrency)
        tasks = [
            judge_one_job(
                sem, client, db, job,
                career_profile, candidate_preferences,
                job['sonnet_coverage'], results,
            )
            for job in jobs
        ]
        await asyncio.gather(*tasks)

    wall_time = time.time() - wall_start
    _print_summary(results, wall_time)

    outfile = os.path.join(os.path.dirname(__file__), '..', '_kimi_judge_results.json')
    with open(outfile, 'w', encoding='utf-8') as fp:
        json.dump(results, fp, indent=2, ensure_ascii=False)
    print(f"\nDetailed results saved to {outfile}")

    # Clean up checkpoint and results file on success
    if os.path.exists(CHECKPOINT_FILE):
        os.remove(CHECKPOINT_FILE)
        print(f"Checkpoint cleaned up")
    if os.path.exists(outfile):
        os.remove(outfile)
        print(f"Results file cleaned up")


if __name__ == '__main__':
    asyncio.run(main())

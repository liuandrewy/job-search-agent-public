#!/usr/bin/env python3
"""Sequential Kimi extract + grade — one job at a time with retry."""

import sys
sys.stdout.reconfigure(encoding='utf-8')

import os
import json
import time
import subprocess
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from dotenv import load_dotenv
load_dotenv()

from openai import OpenAI, APIStatusError, APITimeoutError

from src.storage.supabase_client import SupabaseClient
from scripts.jd_grade_helper import (
    _build_single_grade_prompt,
    _extract_json_from_response,
    _validate_and_upsert_single,
    _read_candidate_inputs,
    normalize_jd_requirements,
)


WORKER_API_KEY_ENV = {
    'A': 'KIMI_API_KEY',
    'B': 'KIMI_JUDGE_API_KEY',
}

WORKER_IDS_FILE = {
    'A': '_kimi_worker_A_ids.json',
    'B': '_kimi_worker_B_ids.json',
}


def _is_server_error(exc):
    """Return True if the exception is a retryable server-side error (5xx, timeout)."""
    if isinstance(exc, APITimeoutError):
        return True
    if isinstance(exc, APIStatusError) and exc.status_code >= 500:
        return True
    return False


def _resolve_worker(worker):
    """Validate worker ID and return normalized worker + key env var."""
    normalized = (worker or '').strip().upper()
    if normalized not in WORKER_API_KEY_ENV:
        print(
            f"Error: --worker must be one of {sorted(WORKER_API_KEY_ENV.keys())}, got: {worker}",
            file=sys.stderr,
        )
        sys.exit(1)
    return normalized, WORKER_API_KEY_ENV[normalized]


def _make_kimi_client(api_key_env='KIMI_API_KEY'):
    """Create OpenAI client."""
    api_key = os.environ.get(api_key_env)
    if not api_key:
        print(f"Error: {api_key_env} not set in environment", file=sys.stderr)
        sys.exit(1)
    base_url = os.environ.get('KIMI_BASE_URL', 'https://integrate.api.nvidia.com/v1')
    base_url = base_url.replace('/chat/completions', '').rstrip('/')
    return OpenAI(api_key=api_key, base_url=base_url)


def _prepare_worker_splits(triage_pass=True, min_score=None):
    """Run split preparation so worker ID files are ready for this run."""
    script_path = os.path.join(os.path.dirname(__file__), 'kimi_prepare_worker_splits.py')
    cmd = [sys.executable, script_path]
    if min_score is not None:
        cmd.extend(['--min-score', str(min_score)])
    elif triage_pass:
        cmd.append('--triage-pass')
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print('Error: failed to prepare worker split files.', file=sys.stderr)
        if result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr)
        if result.stdout.strip():
            print(result.stdout.strip(), file=sys.stderr)
        sys.exit(result.returncode)
    if result.stdout.strip():
        print(result.stdout.strip())


def _call_kimi(client, prompt, thinking=True):
    """Call Kimi API. Returns (answer, finish_reason) or raises."""
    model = os.environ.get('KIMI_MODEL', 'moonshotai/kimi-k2.5')
    response = client.chat.completions.create(
        model=model,
        messages=[{'role': 'user', 'content': prompt}],
        temperature=1.0 if thinking else 0.7,
        top_p=0.95,
        max_tokens=16384,
        extra_body={'chat_template_kwargs': {'thinking': thinking}},
    )

    choice = response.choices[0]
    answer = choice.message.content or ''
    if isinstance(answer, list):
        answer = ''.join(
            part.get('text', '') if isinstance(part, dict) else str(part)
            for part in answer
        )
    finish_reason = getattr(choice, 'finish_reason', None)
    return answer, finish_reason


# ---------------------------------------------------------------------------
# EXTRACT — parse description_full into structured jd_requirements
# ---------------------------------------------------------------------------

EXTRACT_PROMPT_TEMPLATE = """Extract the smallest complete set of job requirements needed to evaluate candidate fit.

JOB: {title} at {company}
LOCATION: {location}

JOB DESCRIPTION:
{description}

PRIMARY GOAL
Return a compact, high-signal requirement set for grading.
The output must contain between 10 and 20 items.
Prefer 14-18 items.
Do not exceed 20 items. This cap is strict — if you have more, merge until you are at or below 20.

EXTRACTION RULES
1. Capture all material hiring criteria, but compress aggressively.
   Include only requirements that would meaningfully DIFFERENTIATE candidates.
   Ask: "Would two otherwise-qualified candidates score differently on this item?"
   If no, drop it.

2. Hard constraints must always be preserved.
   Always keep explicit year thresholds, people-management requirements, domain requirements,
   location or in-office requirements, travel, work authorization, clearance, relocation,
   compensation-sensitive seniority signals, and required tools or methods.

3. Merge overlapping requirements aggressively.
   If two bullets test the same underlying skill/experience and a grader would give them
   the same grade, they MUST be merged into one item with the more specific wording.
   Common overlaps to watch for:
   - "4+ years management experience" + "led and motivated a team" → merge into the year-threshold version
   - "Set regional growth targets" + "Own business outcomes for a region" → same thing, keep one
   - "Strong communication" + "communicate with executives" → merge into the specific one
   - "Bias toward action" + "move deliberately and with speed" → both boilerplate, drop both

4. Split only when the parts would be graded DIFFERENTLY.
   "5+ years in strategy AND experience in financial modeling" → split (different skills).
   "Bias toward action and willingness to get hands dirty" → do NOT split (both boilerplate, drop both).

5. Prefer evaluation-ready wording.
   Write each item so a grader can assess it directly against a resume.

6. Drop generic soft skills and boilerplate — be aggressive about this.
   These ALWAYS grade as match/strong_match and add zero signal. Drop them all:
   - "bias toward action", "moves with urgency", "moves deliberately and with speed"
   - "strong communication skills", "excellent written and verbal communication"
   - "team player", "collaborative", "works well with others"
   - "ownership mentality", "takes initiative", "self-starter"
   - "works well in ambiguity", "comfortable with uncertainty", "thrives in fast-paced environments"
   - "willingness to get hands dirty", "rolls up sleeves"
   - "openness to feedback", "growth mindset", "intellectually curious"
   - "desire for responsibility", "passionate about [mission]"
   - "attention to detail", "organized", "reliable"
   - "commitment to DEI", "values diversity", non-discrimination statements
   EXCEPTION: Keep a soft skill ONLY if it has a specific, measurable threshold
   (e.g., "8+ years of cross-functional leadership" — the years make it a hard filter).

7. Drop legal/compliance boilerplate sections entirely.
   Most JDs end with EEO statements, non-discrimination policies, accommodation notices,
   or DEI commitments. These are NOT hiring criteria. Do not extract anything from these sections.
   Look for markers like: "Our Commitment to Diversity", "Equal Opportunity Employer",
   "Statement of Non-Discrimination", "Notice to Applicants".

8. Keep optional items only if they are decision-relevant.
   Include preferred credentials or bonus experience only if they could materially affect fit
   (e.g., "MBA preferred", "logistics experience a plus"). Drop "nice-to-have" soft skills.

9. Bachelor's degree: Only include if the role is entry-level or the JD explicitly treats it
   as a hard filter. For senior roles (8+ years experience), a bachelor's degree is universal
   and adds no signal. Drop it. Keep MBA/Masters if listed as preferred.

QUALITY CHECK BEFORE RETURNING
Count your items. If you have more than 20, you MUST merge until at or below 20.
Then review each item and ask:
- Would two qualified candidates plausibly score differently on this? (If no → drop it)
- Is this item already covered by another item? (If yes → merge)
- Is this from a legal/EEO/DEI boilerplate section? (If yes → drop it)
- Is this a generic soft skill without a measurable threshold? (If yes → drop it)

CLASSIFICATION - `type` field:
- `responsibility` - Core day-to-day ownership or deliverables
- `experience` - Years, domain background, prior role scope, leadership history
- `skill` - Concrete methods, tools, analytical capabilities, or functional capabilities
- `education` - Degrees, certifications, or formal credentials
- `other` - Location, travel, clearance, work authorization, in-office cadence, or similar constraints

CLASSIFICATION - `required` field:
- `true` - Explicitly required or clearly central to hiring. Default to `true` if ambiguous.
- `false` - Explicitly preferred, bonus, or nice-to-have.

OUTPUT: Return ONLY a JSON array, no markdown fences, no explanation:
[
  {{"id": 1, "text": "5+ years in strategy and operations", "type": "experience", "required": true}},
  {{"id": 2, "text": "MBA or equivalent preferred", "type": "education", "required": false}},
  {{"id": 3, "text": "Own the quarterly business review process end-to-end", "type": "responsibility", "required": true}}
]"""


def _extract_json_array_from_response(content: str) -> list:
    """Extract a JSON array from model output text."""
    import re
    text = (content or '').strip()
    if not text:
        raise ValueError("Empty response")

    # Strip markdown fences
    fence_match = re.search(r'```(?:json)?\s*\n?([\s\S]*?)\n?\s*```', text, flags=re.IGNORECASE)
    if fence_match:
        text = fence_match.group(1).strip()

    # Try direct parse
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return parsed
    except json.JSONDecodeError:
        pass

    # Try finding array in text
    arr_match = re.search(r'(\[[\s\S]*\])', text)
    if arr_match:
        try:
            parsed = json.loads(arr_match.group(1))
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            pass

    raise ValueError(f"Could not extract JSON array (length={len(content or '')})")


def _validate_requirements(reqs):
    """Validate extracted requirements array. Returns cleaned list or raises."""
    if not isinstance(reqs, list) or len(reqs) == 0:
        raise ValueError("Empty or non-list requirements")
    cleaned = []
    for i, r in enumerate(reqs):
        if not isinstance(r, dict):
            raise ValueError(f"Requirement {i} is not a dict")
        text = r.get('text', '').strip()
        if not text:
            continue
        cleaned.append({
            'id': len(cleaned) + 1,
            'text': text,
            'type': r.get('type', 'other'),
            'required': r.get('required', True),
        })
    if len(cleaned) < 3:
        raise ValueError(f"Only {len(cleaned)} requirements extracted — too few")
    return cleaned


def extract_requirements(client, db, job):
    """Extract jd_requirements from description_full via Kimi. Returns (reqs, elapsed) or raises."""
    prompt = EXTRACT_PROMPT_TEMPLATE.format(
        title=job['title'],
        company=job['company_name'],
        location=job.get('location') or 'Not specified',
        description=job['description_full'],
    )
    start = time.time()
    answer, finish_reason = _call_kimi(client, prompt, thinking=False)
    elapsed = time.time() - start

    if finish_reason == 'length':
        raise ValueError("finish_reason=length (truncated)")

    reqs = _extract_json_array_from_response(answer)
    reqs = _validate_requirements(reqs)

    # Write to DB
    db.client.table('jobs').update({
        'jd_requirements': reqs
    }).eq('id', job['id']).execute()

    return reqs, elapsed


# ---------------------------------------------------------------------------
# GRADE — grade extracted requirements against resume
# ---------------------------------------------------------------------------

def grade_one(client, db, job, career_profile, candidate_preferences):
    """Extract (if needed) + grade one job. Returns (status, detail_dict)."""
    job_id = job['id']
    label = f"{job['company_name']} — {job['title']}"
    total_start = time.time()
    extract_elapsed = 0

    # Step 1: Extract requirements if missing
    reqs = normalize_jd_requirements(job.get('jd_requirements'))
    if not reqs:
        if not job.get('description_full'):
            return 'error', {
                'job_id': job_id, 'label': label,
                'error': 'No description_full — cannot extract',
                'elapsed': 0,
            }
        try:
            print(f"  EXTRACT...", end=' ', flush=True)
            reqs, extract_elapsed = extract_requirements(client, db, job)
            job['jd_requirements'] = reqs
            print(f"{len(reqs)} reqs ({extract_elapsed:.0f}s)", flush=True)
        except Exception as exc:
            elapsed = time.time() - total_start
            status = 'retry' if _is_server_error(exc) else 'error'
            return status, {
                'job_id': job_id, 'label': label,
                'error': f"Extract: {type(exc).__name__}: {str(exc)[:200]}",
                'elapsed': elapsed,
            }
        # Pause between extract and grade calls
        time.sleep(3)

    # Step 2: Grade
    prompt = _build_single_grade_prompt(job, career_profile, candidate_preferences)

    try:
        answer, finish_reason = _call_kimi(client, prompt, thinking=True)
    except Exception as exc:
        elapsed = time.time() - total_start
        status = 'retry' if _is_server_error(exc) else 'error'
        return status, {
            'job_id': job_id, 'label': label,
            'error': f"{type(exc).__name__}: {str(exc)[:200]}",
            'elapsed': elapsed,
        }

    elapsed = time.time() - total_start

    if finish_reason == 'length':
        return 'truncated', {
            'job_id': job_id, 'label': label,
            'error': 'finish_reason=length', 'elapsed': elapsed,
        }

    try:
        data = _extract_json_from_response(answer)
    except ValueError as exc:
        return 'error', {
            'job_id': job_id, 'label': label,
            'error': f"JSON parse: {exc}", 'elapsed': elapsed,
        }

    try:
        outcome = _validate_and_upsert_single(db, job_id, 'kimi', data)
    except Exception as exc:
        return 'error', {
            'job_id': job_id, 'label': label,
            'error': f"Validate/upsert: {type(exc).__name__}: {str(exc)[:200]}", 'elapsed': elapsed,
        }

    return 'ok', {
        'job_id': job_id, 'label': label,
        'coverage': outcome['coverage'],
        'industry_fit': outcome['industry_fit'],
        'strong': outcome['strong'], 'match': outcome['match'],
        'partial': outcome['partial'], 'gap': outcome['gap'],
        'elapsed': elapsed,
        'extracted': extract_elapsed > 0,
    }


def _cleanup_stale_temp_files():
    """Remove leftover temp files from previous kimi grading runs."""
    from scripts.cleanup_temp import cleanup_temp_files
    patterns = [
        '_kimi_sequential_results_*.json',
        '_kimi_worker_*_ids.json',
        '_kimi_worker_*.log',
        '_kimi_worker_*.err.log',
        '_kimi_worker_*.out.log',
        '_kimi_unscored_ids.json',
    ]
    count, _ = cleanup_temp_files(patterns=patterns, dry_run=False)
    if count:
        print(f'Cleaned up {count} stale temp file(s) from previous runs')


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--ids-file', default=None, help='Override input ID file (defaults by worker)')
    parser.add_argument('--limit', type=int, default=50)
    parser.add_argument('--min-score', type=int, default=None, help='Minimum resume_fit_score (overrides --triage-pass)')
    parser.add_argument('--triage-pass', action=argparse.BooleanOptionalAction, default=True, help='Only process triage-PASS jobs (default: true)')
    parser.add_argument('--delay', type=int, default=3, help='Seconds between calls')
    parser.add_argument('--worker', default='A', help='Worker ID (A or B)')
    parser.add_argument(
        '--prepare-split',
        action=argparse.BooleanOptionalAction,
        default=True,
        help='Prepare worker A/B ID snapshots before running (default: on when using worker defaults)',
    )
    args = parser.parse_args()

    _cleanup_stale_temp_files()

    worker, api_key_env = _resolve_worker(args.worker)
    if args.prepare_split and args.ids_file is None:
        _prepare_worker_splits(triage_pass=args.triage_pass, min_score=args.min_score)
    ids_file = args.ids_file or WORKER_IDS_FILE[worker]
    if not os.path.exists(ids_file):
        print(f"Error: IDs file not found: {ids_file}", file=sys.stderr)
        sys.exit(1)

    db = SupabaseClient()

    with open(ids_file, encoding='utf-8') as f:
        all_ids = json.load(f)

    # Filter out already-scored (any model)
    already_scored = set()
    for i in range(0, len(all_ids), 20):
        batch = all_ids[i:i+20]
        scored = db.client.table('requirement_matches').select('job_id').in_('job_id', batch).execute().data
        already_scored.update(s['job_id'] for s in scored)

    remaining = [jid for jid in all_ids if jid not in already_scored][:args.limit]

    # Fetch job data for all remaining (enforce base eligibility + gradable)
    jobs_by_id = {}
    needs_extract = 0
    for i in range(0, len(remaining), 10):
        batch = remaining[i:i+10]
        query = (
            db.client.table('jobs')
            .select('id, title, company_name, location, description_full, jd_requirements')
            .eq('is_hidden', False)
            .eq('passes_title_filter', True)
            .is_('duplicate_of', 'null')
            .not_.is_('description_full', 'null')
            .in_('id', batch)
        )
        if args.min_score is not None:
            query = query.gte('resume_fit_score', args.min_score)
        elif args.triage_pass:
            query = query.eq('triage_verdict', 'PASS')
        else:
            query = query.not_.is_('resume_fit_score', 'null')
        rows = query.execute().data
        for r in rows:
            reqs = normalize_jd_requirements(r.get('jd_requirements'))
            if reqs:
                r['jd_requirements'] = reqs
            else:
                needs_extract += 1
            jobs_by_id[r['id']] = r

    target = [jobs_by_id[jid] for jid in remaining if jid in jobs_by_id]

    results_file = f'_kimi_sequential_results_{worker}.json'

    print(f"=== Kimi Extract + Grade [Worker {worker}] ===")
    print(f"IDs file: {ids_file}")
    print(f"API key env: {api_key_env} | Results: {results_file}")
    print(f"Already scored (any model): {len(already_scored)} | To grade: {len(target)} ({needs_extract} need extraction)")
    print()

    career_profile, candidate_preferences = _read_candidate_inputs()

    client = _make_kimi_client(api_key_env)

    results = []
    ok_count = 0
    fail_count = 0
    retry_count = 0
    max_retries_per_job = 2
    retry_tracker = {}  # job_id -> retry count
    wall_start = time.time()

    try:
        idx = 0
        while idx < len(target):
            job = target[idx]
            label = f"{job['company_name']} — {job['title']}"
            retries = retry_tracker.get(job['id'], 0)
            retry_tag = f" (retry #{retries})" if retries > 0 else ""
            print(f"[{idx+1}/{len(target)}] {label}{retry_tag}", flush=True)

            status, detail = grade_one(client, db, job, career_profile, candidate_preferences)

            if status == 'ok':
                ok_count += 1
                results.append({'status': status, **detail})
                ext = " [E+G]" if detail.get('extracted') else ""
                print(f"  OK {detail['coverage']:3d}% {detail['industry_fit']:8s} ({detail['elapsed']:.0f}s){ext}", flush=True)
            elif status == 'retry':
                prior = retry_tracker.get(job['id'], 0)
                if prior < max_retries_per_job:
                    retry_tracker[job['id']] = prior + 1
                    retry_count += 1
                    target.append(job)  # requeue to end
                    print(f"  SERVER ERROR — requeued to back (attempt {prior+1}/{max_retries_per_job}): {detail['error']} ({detail['elapsed']:.0f}s)", flush=True)
                else:
                    fail_count += 1
                    results.append({'status': 'error', **detail})
                    print(f"  FAIL (max retries): {detail['error']} ({detail['elapsed']:.0f}s)", flush=True)
            elif status == 'truncated':
                fail_count += 1
                results.append({'status': status, **detail})
                print(f"  TRUNCATED ({detail['elapsed']:.0f}s)", flush=True)
            else:
                fail_count += 1
                results.append({'status': status, **detail})
                print(f"  FAIL: {detail['error']} ({detail['elapsed']:.0f}s)", flush=True)

            # Save progress after each job
            with open(results_file, 'w', encoding='utf-8') as f:
                json.dump(results, f, indent=2, ensure_ascii=False)

            if idx < len(target) - 1:
                time.sleep(args.delay)
            idx += 1
    finally:
        client.close()

    wall_time = time.time() - wall_start
    print(f"\n{'='*60}")
    print(f"DONE in {wall_time:.0f}s ({wall_time/60:.1f}min)")
    print(f"  OK: {ok_count} | Failed: {fail_count} | Retries: {retry_count}")

    if ok_count:
        coverages = [r['coverage'] for r in results if r['status'] == 'ok']
        from collections import Counter
        fits = Counter(r['industry_fit'] for r in results if r['status'] == 'ok')
        print(f"  Coverage: min={min(coverages)}% max={max(coverages)}% avg={sum(coverages)/len(coverages):.0f}%")
        print(f"  Industry fit: {dict(fits)}")

    # Clean up temp files created during this run
    for f in [ids_file, results_file]:
        if os.path.exists(f):
            os.remove(f)
            print(f"Cleaned up: {f}")


if __name__ == '__main__':
    main()

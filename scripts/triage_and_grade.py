#!/usr/bin/env python3
"""Unified triage-then-grade pipeline.

1. Triage: Claude Opus title-only triage on untriaged jobs (resume_fit_score IS NULL)
2. Grade: For jobs that PASS triage, run DeepSeek grader + Kimi judge in parallel as subprocesses

Usage:
    # Full pipeline: triage untriaged, then grade+judge those that pass
    py scripts/triage_and_grade.py

    # Triage only (no grading)
    py scripts/triage_and_grade.py --triage-only

    # Grade only (skip triage, grade eligible ungraded jobs)
    py scripts/triage_and_grade.py --grade-only

    # Control limits
    py scripts/triage_and_grade.py --triage-limit 200 --grade-limit 50 --judge-limit 20

    # Dry run (show what would happen)
    py scripts/triage_and_grade.py --dry-run

Env vars required:
    ANTHROPIC_API_KEY   — Claude Opus for triage
    OPENROUTER_API_KEY  — DeepSeek V3.2 for JD requirement grading
    KIMI_API_KEY        — Kimi K2.5 for blind judge review
"""

import sys
sys.stdout.reconfigure(encoding='utf-8')

import os
import json
import subprocess
import time
import argparse
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from dotenv import load_dotenv
load_dotenv()

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPTS_DIR)

# ── Triage via Claude Code CLI (uses Max subscription) ──

TRIAGE_BATCH_SIZE = 50

# CUSTOMIZE: Replace the candidate profile below with your own career details
TRIAGE_SYSTEM = """You are a sharp triage agent. From ONLY the job title and company name, classify each job as PASS or FAIL.

## Candidate Profile
**Jane Smith** — Senior Manager of Strategy & Ops
- 8 years experience: management consulting (McKinsey) → TechCorp product ops → GrowthCo (Series B SaaS startup, Senior Manager)
- Target: Strategy & Ops, BizOps, Chief-of-Staff, Program Management roles
- Seniority: Manager / Senior Manager / Director (6-12yr range)
- Comp floor: $150K base

## FAIL rules — reject if the title clearly signals ANY of these:

| fail_reason | Signal from title |
|---|---|
| too_junior | Entry-level titles: Associate, Coordinator, Analyst (without "Senior"/"Lead"/"Principal"), Specialist, Representative, Assistant. Exception: "Associate Director", "Sr Associate" = PASS. |
| wrong_function | Title is clearly: Engineering/Developer, Sales/Account Executive/AE/BDR/SDR, Marketing/Growth/Content/SEO, Recruiting/Talent Acquisition, Design/UX/UI, Legal/Counsel/Attorney, Accounting/Controller/Tax, Clinical/Nursing/Medical, Data Scientist/ML Engineer, Security/InfoSec, Customer Support/Success (non-ops). PASS these: Product Manager/PM, Sales Ops, Revenue Ops, FP&A, Biz Ops, Strategy & Ops. |
| wrong_seniority | VP or above (SVP, EVP, C-suite, President, Managing Director, Partner, Head of [entire large function]). Exception: "VP of Ops" at a startup = PASS since title inflation is common. Use company context — if the company is a well-known large enterprise, VP likely means true VP = FAIL. |
| wrong_specialty | Title indicates a narrow specialty the candidate can't bridge: Sustainability, ESG, Conservation, Compliance, Regulatory, Clinical Operations, Supply Chain (pure logistics execution), Tax, Audit, Procurement, Facilities, Real Estate, Philanthropy/Grants. |

## PASS rule:
If the title sounds like it COULD be strategy, operations, biz ops, chief of staff, program management, or product management at the right level — PASS. When genuinely ambiguous, PASS.

## Output format
Return a JSON array, one object per job:
{"id":"...","verdict":"PASS"|"FAIL","fail_reason":null|"too_junior"|"wrong_function"|"wrong_seniority"|"wrong_specialty","one_liner":"<title> at <company> - <2-3 word reason>"}

Return ONLY the JSON array."""


def get_supabase():
    from src.storage.supabase_client import get_client
    return get_client()


def fetch_untriaged_jobs(db, limit=600):
    """Fetch jobs with resume_fit_score IS NULL, passes_title_filter, not hidden, not dupe."""
    query = (
        db.table('jobs')
        .select('id, title, company_name, description_full, description_snippet, salary_text')
        .eq('is_hidden', False)
        .not_.is_('location_bucket', 'null')
        .eq('passes_title_filter', True)
        .is_('duplicate_of', 'null')
        .is_('resume_fit_score', 'null')
        .limit(limit)
    )
    result = query.execute()
    return result.data or []


def triage_batch(jobs):
    """Triage a batch of jobs using Claude Code CLI (uses Max subscription). Returns list of results."""
    job_texts = '\n'.join(f"- {j['id']} | {j['title']} | {j['company_name']}" for j in jobs)

    prompt = f"{TRIAGE_SYSTEM}\n\nTriage these {len(jobs)} jobs:\n\n{job_texts}"

    # Strip ANTHROPIC_API_KEY so CLI uses Max subscription auth, not the prepaid API key
    env = {k: v for k, v in os.environ.items() if k != 'ANTHROPIC_API_KEY'}

    result = subprocess.run(
        ['claude', '-p', '--model', 'opus'],
        input=prompt,
        capture_output=True,
        text=True,
        encoding='utf-8',
        errors='replace',
        timeout=120,
        env=env,
    )

    if result.returncode != 0:
        err_detail = result.stderr[:500] if result.stderr.strip() else result.stdout[:500]
        raise RuntimeError(f'Claude CLI exited with code {result.returncode}: {err_detail}')

    raw = result.stdout

    import re
    match = re.search(r'\[[\s\S]*\]', raw)
    results = json.loads(match.group(0)) if match else json.loads(raw)

    return results


def write_triage_results(db, jobs, results):
    """Write triage results to DB. Returns (pass_count, fail_count)."""
    result_map = {r['id']: r for r in results}
    pass_count = 0
    fail_count = 0
    pass_ids = []

    for job in jobs:
        r = result_map.get(job['id'])
        if not r:
            continue

        score = 7 if r['verdict'] == 'PASS' else 1
        reasoning = (
            f"TRIAGE PASS: {r['one_liner']}" if r['verdict'] == 'PASS'
            else f"TRIAGE FAIL [{r['fail_reason']}]: {r['one_liner']}"
        )

        db.table('jobs').update({
            'resume_fit_score': score,
            'resume_fit_reasoning': reasoning,
            'resume_scored_at': datetime.now(timezone.utc).isoformat(),
            'resume_scored_by': 'claude-opus-triage',
            'resume_description_quality': 'full' if job.get('description_full') else ('snippet' if job.get('description_snippet') else 'none'),
            'resume_salary_available': bool(job.get('salary_text')),
            'flagged_for_rescore': False,
        }).eq('id', job['id']).execute()

        if r['verdict'] == 'PASS':
            pass_count += 1
            pass_ids.append(job['id'])
        else:
            fail_count += 1

    return pass_count, fail_count, pass_ids


def run_triage(db, limit=200, dry_run=False):
    """Run title-only triage on untriaged jobs. Returns list of PASS job IDs."""
    print('=== PHASE 1: TRIAGE ===')
    jobs = fetch_untriaged_jobs(db, limit=limit)
    print(f'  Found {len(jobs)} untriaged jobs')

    if not jobs:
        print('  Nothing to triage.')
        return []

    if dry_run:
        print(f'  [DRY RUN] Would triage {len(jobs)} jobs')
        return []

    all_pass_ids = []
    total_pass = 0
    total_fail = 0
    start = time.time()

    for i in range(0, len(jobs), TRIAGE_BATCH_SIZE):
        batch = jobs[i:i + TRIAGE_BATCH_SIZE]
        batch_num = i // TRIAGE_BATCH_SIZE + 1
        total_batches = (len(jobs) + TRIAGE_BATCH_SIZE - 1) // TRIAGE_BATCH_SIZE

        print(f'  Batch {batch_num}/{total_batches} ({len(batch)} jobs)...', end=' ', flush=True)

        try:
            results = triage_batch(batch)

            pass_count, fail_count, pass_ids = write_triage_results(db, batch, results)
            total_pass += pass_count
            total_fail += fail_count
            all_pass_ids.extend(pass_ids)

            print(f'{pass_count} PASS, {fail_count} FAIL')
        except Exception as e:
            print(f'ERROR: {e}')

    elapsed = time.time() - start
    print(f'\n  Triage complete: {total_pass} PASS, {total_fail} FAIL in {elapsed:.0f}s')
    return all_pass_ids


def run_graders(grade_limit=50, judge_limit=20, dry_run=False):
    """Run DeepSeek grader and Kimi judge as parallel subprocesses."""
    print('\n=== PHASE 2: DEEPSEEK GRADE + KIMI JUDGE ===')

    python = sys.executable
    grader_cmd = [
        python, os.path.join(SCRIPTS_DIR, 'deepseek_parallel_extract_grade.py'),
        '--limit', str(grade_limit),
        '--concurrency', '5',
        '--triage-pass',
    ]
    judge_cmd = [
        python, os.path.join(SCRIPTS_DIR, 'kimi_judge.py'),
        '--min-coverage', '0',
        '--limit', str(judge_limit),
        '--concurrency', '5',
        '--unscored',
    ]

    if dry_run:
        print(f'  [DRY RUN] Would run:')
        print(f'    DeepSeek grader: {" ".join(grader_cmd)}')
        print(f'    Kimi judge:      {" ".join(judge_cmd)}')
        return

    print(f'  Starting DeepSeek grader (limit={grade_limit}) and Kimi judge (limit={judge_limit}) in parallel...')
    start = time.time()

    procs = {}

    # Start DeepSeek grader
    print(f'  [grader] Starting: deepseek_parallel_extract_grade.py --limit {grade_limit}')
    procs['grader'] = subprocess.Popen(
        grader_cmd,
        cwd=PROJECT_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding='utf-8',
        errors='replace',
    )

    # Start Kimi judge
    print(f'  [judge]  Starting: kimi_judge.py --unscored --limit {judge_limit}')
    procs['judge'] = subprocess.Popen(
        judge_cmd,
        cwd=PROJECT_ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding='utf-8',
        errors='replace',
    )

    # Stream output from both processes using threads (Windows-compatible)
    import threading

    def stream_output(name, pipe):
        for line in pipe:
            print(f'  [{name:6s}] {line.rstrip()}')
        pipe.close()

    threads = []
    for name, proc in procs.items():
        t = threading.Thread(target=stream_output, args=(name, proc.stdout), daemon=True)
        t.start()
        threads.append(t)

    # Wait for all output threads and processes
    for t in threads:
        t.join()

    results = {}
    for name, proc in procs.items():
        proc.wait()
        results[name] = proc.returncode

    elapsed = time.time() - start
    print(f'\n  Phase 2 complete in {elapsed:.0f}s ({elapsed / 60:.1f}min)')
    for name, rc in results.items():
        status = 'OK' if rc == 0 else f'FAILED (exit {rc})'
        print(f'    {name}: {status}')


def main():
    parser = argparse.ArgumentParser(description='Triage untriaged jobs, then grade+judge those that pass')
    parser.add_argument('--triage-only', action='store_true', help='Only run triage, skip grading')
    parser.add_argument('--grade-only', action='store_true', help='Skip triage, only run graders')
    parser.add_argument('--triage-limit', type=int, default=600, help='Max jobs to triage (default: 600)')
    parser.add_argument('--grade-limit', type=int, default=50, help='Max jobs for Kimi grader (default: 50)')
    parser.add_argument('--judge-limit', type=int, default=20, help='Max jobs for Kimi judge (default: 20)')
    parser.add_argument('--dry-run', action='store_true', help='Show what would happen without executing')
    args = parser.parse_args()

    print(f'=== Triage & Grade Pipeline — {datetime.now().strftime("%Y-%m-%d %H:%M")} ===\n')

    db = get_supabase()

    if not args.grade_only:
        pass_ids = run_triage(db, limit=args.triage_limit, dry_run=args.dry_run)
    else:
        pass_ids = []
        print('=== PHASE 1: TRIAGE (skipped) ===')

    if not args.triage_only:
        run_graders(
            grade_limit=args.grade_limit,
            judge_limit=args.judge_limit,
            dry_run=args.dry_run,
        )
    else:
        print('\n=== PHASE 2: GRADE + JUDGE (skipped) ===')

    print('\n=== DONE ===')


if __name__ == '__main__':
    main()

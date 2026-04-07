"""Async state machine orchestrator for deterministic auto-apply (Path B).

Python controls flow. LLM is a subroutine called in specific phases only.
Every compliance gate (validation, confirmation, logging) is a hardcoded
Python function call that cannot be skipped.

All browser/LLM/UI phases are implemented: NAVIGATE, READ_JD, ASSESS,
OPEN_FORM, SCAN, FILL, REVIEW, VALIDATE, CONFIRM, SUBMIT.
"""

from __future__ import annotations

import asyncio
import enum
import logging
import os
import re
import signal
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from src.apply.ipc import write_request, poll_response, write_response, cleanup as ipc_cleanup
from src.apply.prefilter import prefilter, extract_salaries_from_text
from src.apply.logger_io import (
    load_session_state,
    write_session_state,
    update_session_state,
    append_apply_log,
    append_skip_log,
    append_validator_log,
    append_free_response_log,
)

logger = logging.getLogger(__name__)

# Fix Windows cp1252 encoding crashes when printing JD text with Unicode chars
if sys.stdout and hasattr(sys.stdout, 'reconfigure'):
    try:
        sys.stdout.reconfigure(errors='replace')
    except Exception:
        pass

# OPEN_FORM subagent prompt (ATS-agnostic)
OPEN_FORM_PROMPT = """\
You are opening a job application form. The browser is already on the job page.

1. Call browser_snapshot() to see the current page.
2. Find the Apply/Application button and click it using browser_click().
3. Wait 3 seconds, then browser_snapshot() again to verify the form loaded.
4. If you see a MyGreenhouse autofill popup, click past it.
5. If you see email verification inputs, look for a code in the page and enter it.
6. If you see a CAPTCHA, return {"status": "captcha", "details": "type of captcha"}.
7. If the form requires multiple pages/steps (Workday-style wizard), return {"status": "multi_page", "details": "description"}.
8. If the form is now open and visible with input fields, return {"status": "form_open"}.
9. If something went wrong, return {"status": "error", "details": "what happened"}.

Respond with ONLY the JSON status object, no other text."""

# ---------------------------------------------------------------------------
# Phase enum
# ---------------------------------------------------------------------------


class Phase(enum.Enum):
    INIT = 'INIT'
    PRE_FILTER = 'PRE_FILTER'
    NAVIGATE = 'NAVIGATE'
    READ_JD = 'READ_JD'
    ASSESS = 'ASSESS'
    OPEN_FORM = 'OPEN_FORM'
    SCAN = 'SCAN'
    FILL = 'FILL'
    REVIEW = 'REVIEW'
    VALIDATE = 'VALIDATE'
    CONFIRM = 'CONFIRM'
    SUBMIT = 'SUBMIT'
    LOG = 'LOG'
    NEXT = 'NEXT'


# ---------------------------------------------------------------------------
# Transition table: (phase, outcome) -> next_phase
#
# Hardcoded, not LLM-decided.
# ---------------------------------------------------------------------------

TRANSITIONS: dict[tuple[Phase, str], Phase] = {
    # PRE_FILTER outcomes
    (Phase.PRE_FILTER, 'pass'):    Phase.NAVIGATE,
    (Phase.PRE_FILTER, 'hide'):    Phase.LOG,
    (Phase.PRE_FILTER, 'skip'):    Phase.LOG,
    (Phase.PRE_FILTER, 'manual'):  Phase.LOG,

    # NAVIGATE outcomes
    (Phase.NAVIGATE, 'ok'):        Phase.READ_JD,
    (Phase.NAVIGATE, 'dead'):      Phase.LOG,
    (Phase.NAVIGATE, 'skip'):      Phase.LOG,

    # READ_JD outcomes
    (Phase.READ_JD, 'ok'):         Phase.ASSESS,
    (Phase.READ_JD, 'hide'):       Phase.LOG,
    (Phase.READ_JD, 'skip'):       Phase.LOG,

    # ASSESS outcomes
    (Phase.ASSESS, 'proceed'):     Phase.OPEN_FORM,
    (Phase.ASSESS, 'hide'):        Phase.LOG,
    (Phase.ASSESS, 'manual'):      Phase.LOG,
    (Phase.ASSESS, 'skip'):        Phase.LOG,

    # OPEN_FORM outcomes
    (Phase.OPEN_FORM, 'ok'):       Phase.SCAN,
    (Phase.OPEN_FORM, 'captcha'):  Phase.SCAN,
    (Phase.OPEN_FORM, 'skip'):     Phase.LOG,

    # SCAN outcomes
    (Phase.SCAN, 'ok'):            Phase.FILL,
    (Phase.SCAN, 'manual'):        Phase.LOG,
    (Phase.SCAN, 'skip'):          Phase.LOG,

    # FILL outcomes
    (Phase.FILL, 'ok'):            Phase.REVIEW,
    (Phase.FILL, 'skip'):          Phase.LOG,

    # REVIEW outcomes
    (Phase.REVIEW, 'ok'):          Phase.VALIDATE,
    (Phase.REVIEW, 'skip'):        Phase.LOG,

    # VALIDATE outcomes
    (Phase.VALIDATE, 'pass'):      Phase.CONFIRM,
    (Phase.VALIDATE, 'block'):     Phase.LOG,

    # CONFIRM outcomes
    (Phase.CONFIRM, 'yes'):        Phase.SUBMIT,
    (Phase.CONFIRM, 'no'):         Phase.LOG,

    # SUBMIT outcomes
    (Phase.SUBMIT, 'ok'):          Phase.LOG,
    (Phase.SUBMIT, 'fail'):        Phase.LOG,

    # LOG always goes to NEXT
    (Phase.LOG, 'done'):           Phase.NEXT,

    # NEXT loops or exits
    (Phase.NEXT, 'continue'):      Phase.PRE_FILTER,
    (Phase.NEXT, 'compaction'):    Phase.NEXT,  # sentinel — handled in code
    (Phase.NEXT, 'done'):          Phase.NEXT,  # sentinel — handled in code
}

# ---------------------------------------------------------------------------
# IPC vs terminal detection
# ---------------------------------------------------------------------------


def _use_ipc() -> bool:
    """Return True if we should use file-based IPC instead of terminal input().

    IPC is used when stdin is not a real TTY (i.e., running under Claude Code Bash).
    When running from a real terminal (--interactive), use input() directly.
    """
    return not sys.stdin.isatty()


# ---------------------------------------------------------------------------
# Lockfile
# ---------------------------------------------------------------------------

LOCKFILE = Path('_auto_apply/path_b.lock')


def _acquire_lock() -> bool:
    """Create lockfile. Returns False if already exists."""
    if LOCKFILE.exists():
        return False
    LOCKFILE.parent.mkdir(parents=True, exist_ok=True)
    LOCKFILE.write_text(f'pid={os.getpid()} started={datetime.now().isoformat()}')
    return True


def _release_lock() -> None:
    """Delete lockfile if it exists."""
    try:
        LOCKFILE.unlink(missing_ok=True)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Compaction threshold
# ---------------------------------------------------------------------------

COMPACTION_THRESHOLD = 25


# ---------------------------------------------------------------------------
# Main orchestrator
# ---------------------------------------------------------------------------


async def run(args: Any) -> None:
    """Main orchestrator loop.

    Args:
        args: Namespace from argparse with:
            - execute (bool): actually submit applications
            - resume (bool): resume from last session
            - limit (int): max jobs to process
            - location (list[str]): location buckets to include
            - dry_run (bool): pre-filter only, no browser
            - dry_submit (bool): fill forms but don't click submit
    """
    # --- Signal handling: Ctrl+C → save state + clean exit ---
    state: dict = {}
    shutdown_requested = False

    def _handle_signal(signum, frame):
        nonlocal shutdown_requested
        shutdown_requested = True
        print('\n\n  Ctrl+C received. Saving state and exiting...')

    signal.signal(signal.SIGINT, _handle_signal)

    # --- Lockfile ---
    if not _acquire_lock():
        print(
            'ERROR: _auto_apply/path_b.lock exists. Another Path B session may be running.\n'
            'If not, delete _auto_apply/path_b.lock and retry.'
        )
        return

    try:
        await _run_inner(args, state, lambda: shutdown_requested)
    finally:
        _release_lock()


async def _run_inner(
    args: Any,
    state: dict,
    is_shutdown: Any,
) -> None:
    """Inner loop, separated for testability."""
    dry_run = getattr(args, 'dry_run', True)
    execute = getattr(args, 'execute', False)
    resume = getattr(args, 'resume', False)
    limit = getattr(args, 'limit', 50)
    location_buckets = getattr(args, 'location', None)
    min_coverage = getattr(args, 'min_coverage', 50)
    step_mode = getattr(args, 'step', False)

    # --- INIT phase ---
    print('=' * 60)
    print('  Path B — Deterministic Auto-Apply Orchestrator')
    mode_label = 'EXECUTE' if execute else 'DRY-RUN'
    if step_mode:
        mode_label += ' + STEP (debug)'
    print(f'  Mode: {mode_label}')
    print('=' * 60)

    # Load or initialize session state
    if resume:
        state.update(load_session_state())
        if state.get('last_processed_rank'):
            print(f'  Resuming from rank {state["last_processed_rank"] + 1}')
    if not state:
        fresh = {
            'session_date': datetime.now().strftime('%Y-%m-%d'),
            'queue_source': f'Path B v3, locations={location_buckets}',
            'last_processed_rank': 0,
            'submitted': [],
            'hidden': [],
            'manual_pile': [],
            'skipped': [],
        }
        state.update(fresh)
        # Write fresh state immediately so regression checks compare against
        # this session, not a stale on-disk file from a prior session.
        write_session_state(state, skip_regression=True)

    # Fetch job queue (import here to avoid import errors when DB not configured)
    # Generate a session_id for apply_queue tracking across runs
    session_id = str(uuid.uuid4())

    try:
        from src.apply.job_selector import fetch_eligible_jobs
        from src.storage.supabase_client import SupabaseClient
        db = SupabaseClient()

        # Seed apply_sessions row so apply_queue FK is satisfied
        try:
            now_iso = datetime.now(timezone.utc).isoformat()
            db.client.table('apply_sessions').insert({
                'id': session_id,
                'status': 'running',
                'total_jobs': limit,
                'started_at': now_iso,
            }).execute()
            logger.info(f'Created apply_session {session_id}')
        except Exception as e:
            logger.warning(f'Could not create apply_session row: {e}')

        queue = fetch_eligible_jobs(
            db,
            min_coverage=min_coverage,
            limit=limit,
            location_buckets=location_buckets,
        )
    except Exception as e:
        logger.error(f'Failed to fetch job queue: {e}')
        print(f'  ERROR: Could not fetch job queue: {e}')
        print('  Provide a queue via --resume or fix DB connection.')
        return

    if not queue:
        print('  No eligible jobs found. Exiting.')
        return

    print(f'  Queue: {len(queue)} jobs')
    print()

    # Determine start rank — when resuming, offset ranks so they never
    # collide with entries from prior launches in the same session.
    start_rank = state.get('last_processed_rank', 0) + 1 if resume else 1

    # Also fetch applied company IDs for prefilter dedup (companies with >= 2 apps)
    try:
        from src.apply.job_selector import _fetch_applied_company_counts
        counts = _fetch_applied_company_counts(db)
        applied_company_ids = {cid for cid, n in counts.items() if n >= 2}
    except Exception:
        applied_company_ids = set()

    jobs_processed = 0

    # --- Main loop: one job at a time ---
    for rank, job in enumerate(queue, start=start_rank):
        if jobs_processed >= limit:
            break
        if is_shutdown():
            print('  Shutdown requested. Saving state...')
            write_session_state(state)
            print(f'  State saved. Resume with: py scripts/auto_apply_v3.py --resume')
            return

        job['_rank'] = rank
        company = job.get('company_name') or '?'
        title = job.get('title') or '?'
        coverage = job.get('_effective_coverage', job.get('_coverage', '?'))
        ats = job.get('_ats_provider') or '?'
        location = job.get('location') or job.get('_location_bucket') or '?'

        print(f'[{rank}/{len(queue)}] {company} — {title} '
              f'({location}, {coverage}% coverage, {ats})')

        # ---------------------------------------------------------------
        # PRE_FILTER
        # ---------------------------------------------------------------
        outcome, reason = prefilter(job, applied_company_ids)
        print(f'  Pre-filter: {outcome.upper()}'
              + (f' — {reason}' if reason else ''))

        if outcome != 'pass':
            if step_mode:
                # In non-interactive (IPC) mode, auto-accept prefilter decisions
                if os.environ.get('PATH_B_IPC'):
                    print(f'  [AUTO] Accepting pre-filter {outcome.upper()}')
                else:
                    user_input = input(
                        f'  [STEP] Pre-filter wants to {outcome.upper()}. '
                        f'Accept? (y=accept, n=override to PASS, s=skip, q=quit): '
                    ).strip().lower()
                    if user_input == 'q':
                        print('  Quitting step mode.')
                        write_session_state(state)
                        return
                    if user_input == 'n':
                        print(f'  [STEP] Overriding pre-filter — treating as PASS')
                        outcome = 'pass'
                        reason = None
                    elif user_input == 's':
                        outcome = 'skip'
                        reason = f'User skipped in step mode (was: {outcome} — {reason})'

            if outcome != 'pass':
                log_outcome = 'hidden' if outcome == 'hide' else outcome
                _log_outcome(
                    job=job, outcome=log_outcome, reason=reason or '',
                    state=state, db=db, rank=rank, session_id=session_id,
                )
                print(f'  {company} — {title} -> {log_outcome.upper()}')
                print(f'    session_state.json: updated (rank {rank})')
                print()

                jobs_processed += 1

                # Compaction check
                if jobs_processed > 0 and jobs_processed % COMPACTION_THRESHOLD == 0:
                    write_session_state(state)
                    print(f'\n  === Compaction at {jobs_processed} jobs ===')
                    print(f'  State saved. Resume: py scripts/auto_apply_v3.py --resume')
                    return

                continue

        # ---------------------------------------------------------------
        # NAVIGATE through SUBMIT — full phase pipeline
        # ---------------------------------------------------------------
        dry_submit = getattr(args, 'dry_submit', False)

        if step_mode:
            # Step mode: run ASSESS (LLM-only, no browser) and pause.
            # Works with --dry-run, --dry-submit, or --execute.
            # After assess, if PROCEED:
            #   - In dry-run: just log and move on
            #   - In dry-submit/execute: pause for Claude Code to handle browser
            outcome, reason = _step_assess(
                job, company, title, location, coverage, rank,
            )
            if outcome == 'quit':
                write_session_state(state)
                return
            if outcome == 'proceed' and (dry_submit or execute):
                # Job passed assess — send IPC request for Claude Code
                # to handle browser phases. Block until response.
                jd_text = job.get('description_full') or ''
                jd_salaries = extract_salaries_from_text(jd_text)
                jd_salary_top = max(jd_salaries) if jd_salaries else None
                jd_salary_range = None
                if jd_salaries and len(jd_salaries) >= 2:
                    jd_salary_range = f'${min(jd_salaries):,} - ${max(jd_salaries):,}'
                elif jd_salaries:
                    jd_salary_range = f'${jd_salaries[0]:,}'

                ipc_request = {
                    'id': f'apply_{rank}',
                    'type': 'browser_apply',
                    'job': {
                        'rank': rank,
                        'company': company,
                        'title': title,
                        'location': location,
                        'coverage': coverage,
                        'ats': ats,
                        'url': job.get('canonical_url') or job.get('outbound_url') or '',
                        'job_id': job.get('id', ''),
                        'location_bucket': job.get('_location_bucket', ''),
                        'jd_salary_top': jd_salary_top,
                        'jd_salary_range': jd_salary_range,
                        'assess_reason': reason,
                    },
                }
                print(f'\n  === IPC: BROWSER APPLY REQUEST ===')
                print(f'  URL: {ipc_request["job"]["url"]}')
                if jd_salary_range:
                    print(f'  JD Salary: {jd_salary_range}')
                print(f'  Assess: {reason}')
                print(f'  Waiting for Claude Code to handle browser phases...')
                print(f'  (polling v3_response.json every 3s, no timeout)')
                sys.stdout.flush()

                write_request(ipc_request)
                try:
                    response = poll_response(timeout_seconds=7200, interval=3.0,
                                             expected_id=ipc_request['id'])
                    outcome = response.get('status', 'skipped')
                    reason = response.get('reason', f'IPC response: {outcome}')
                    print(f'  IPC response: {outcome} — {reason}')
                    sys.stdout.flush()
                except TimeoutError:
                    outcome = 'manual'
                    reason = 'IPC timeout — no response from Claude Code within 2 hours'
                    print(f'  IPC TIMEOUT — routing to manual')
            elif outcome == 'proceed':
                # dry-run step mode: log as skipped (no browser available)
                outcome = 'skipped'
                reason = f'Step dry-run — passed assess ({reason})'
            _log_outcome(
                job=job, outcome=outcome, reason=reason,
                state=state, db=db, rank=rank, session_id=session_id,
            )
            print(f'  {company} — {title} -> {outcome.upper()}')
            print(f'    session_state.json: updated (rank {rank})')
            print()
            sys.stdout.flush()

        elif dry_run and not execute and not dry_submit:
            # Plain dry-run mode, just log the pass and move on
            outcome = 'skipped'
            reason = 'Dry-run mode (pre-filter passed)'
            update_session_state(state, job, outcome, reason, rank)
            append_apply_log(job, outcome, reason)
            print(f'  [DRY-RUN] Would proceed to NAVIGATE')
            print(f'  {company} — {title} -> SKIPPED (dry-run)')
            print(f'    session_state.json: updated (rank {rank})')
            print()

        else:
            # Run the full browser/LLM/UI phase pipeline (no step mode)
            phase_result = await _run_phases(
                job=job,
                rank=rank,
                state=state,
                db=db,
                company=company,
                title=title,
                location=location,
                coverage=coverage,
                ats=ats,
                dry_submit=dry_submit,
                is_shutdown=is_shutdown,
            )
            outcome = phase_result['outcome']
            reason = phase_result['reason']

            # --- LOG phase (unconditional) ---
            _log_outcome(
                job=job,
                outcome=outcome,
                reason=reason,
                state=state,
                db=db,
                rank=rank,
                session_id=session_id,
                essay_qa=phase_result.get('essay_qa'),
            )
            print(f'  {company} — {title} -> {outcome.upper()}')
            print(f'    session_state.json: updated (rank {rank})')
            print()

        jobs_processed += 1

        # Compaction check
        if jobs_processed > 0 and jobs_processed % COMPACTION_THRESHOLD == 0:
            write_session_state(state)
            print(f'\n  === Compaction at {jobs_processed} jobs ===')
            print(f'  State saved. Resume: py scripts/auto_apply_v3.py --resume')
            return

    # --- End of queue ---
    write_session_state(state)

    # Update apply_sessions row with final counts
    try:
        submitted = len(state.get('submitted', []))
        hidden = len(state.get('hidden', []))
        manual = len(state.get('manual_pile', []))
        skipped = len(state.get('skipped', []))
        db.client.table('apply_sessions').update({
            'status': 'completed',
            'total_jobs': jobs_processed,
            'applied_count': submitted,
            'skipped_count': skipped + manual + hidden,
            'completed_at': datetime.now(timezone.utc).isoformat(),
        }).eq('id', session_id).execute()
    except Exception as e:
        logger.warning(f'Could not update apply_session: {e}')

    print(f'\n  Queue complete. {jobs_processed} jobs processed.')
    print(f'  State saved to _auto_apply/session_state.json')


# ---------------------------------------------------------------------------
# Salary floors (used in READ_JD phase for JD-extracted salary gate)
# ---------------------------------------------------------------------------

SALARY_FLOORS = {
    'austin': 175_000,
    'remote': 175_000,
    'sf_ny': 200_000,
    'seattle': 170_000,
    'chi_atl': 170_000,
}

# Salary extraction is imported from prefilter: extract_salaries_from_text


# ---------------------------------------------------------------------------
# Field summary table for terminal UI
# ---------------------------------------------------------------------------

def _print_field_table(fields: list[dict], company: str, title: str,
                       flagged_ids: set | None = None) -> None:
    """Print a formatted field summary table to the terminal."""
    flagged_ids = flagged_ids or set()
    header = f'  {company} — {title}  |  Field Summary'
    print()
    print(f'  {"=" * 60}')
    print(f'  {header}')
    print(f'  {"-" * 60}')
    print(f'  {"#":>3}  {"Field":<22}  {"Value":<22}  {"Status":<8}')
    print(f'  {"-" * 60}')
    for i, f in enumerate(fields, 1):
        label = (f.get('label') or f.get('name') or f.get('id') or '?')[:22]
        value = (f.get('value') or f.get('select_display') or '')[:22]
        fid = f.get('id') or ''
        if fid in flagged_ids:
            status = 'FLAG'
        elif value:
            status = 'OK'
        elif f.get('required'):
            status = 'EMPTY'
        else:
            status = '-'
        print(f'  {i:>3}  {label:<22}  {value:<22}  {status:<8}')
    print(f'  {"=" * 60}')
    print()


_OUTCOME_TO_QUEUE_STATUS = {
    'submitted': 'applied',
    'hidden': 'skipped',
    'manual': 'skipped',
    'skipped': 'skipped',
    'proceed': 'pending',
}


def _record_apply_queue(
    db: Any, job: dict, outcome: str, reason: str, rank: int, session_id: str,
) -> None:
    """Record job outcome in apply_queue so it's excluded in future sessions."""
    if not session_id:
        return
    queue_status = _OUTCOME_TO_QUEUE_STATUS.get(outcome, 'skipped')
    try:
        db.client.table('apply_queue').upsert({
            'session_id': session_id,
            'job_id': job['id'],
            'status': queue_status,
            'error_message': (reason[:500] if reason else None),
            'queue_order': rank,
        }, on_conflict='session_id,job_id').execute()
    except Exception as e:
        logger.error(f'apply_queue upsert failed: {e}')


# ---------------------------------------------------------------------------
# LOG helper (unconditional, called from one place)
# ---------------------------------------------------------------------------

def _log_outcome(
    job: dict,
    outcome: str,
    reason: str,
    state: dict,
    db: Any,
    rank: int,
    session_id: str = '',
    essay_qa: list | None = None,
) -> None:
    """Unconditional logging for every job — the anti-degradation core.

    Called exactly once per job from the main loop.
    """
    # 1. Always: update session state
    update_session_state(state, job, outcome, reason, rank)
    write_session_state(state)

    # 2. Always: append to auto_apply_log.md
    append_apply_log(job, outcome, reason)

    # 3. If hidden/skipped: append to skip log
    if outcome in ('hidden', 'skipped', 'manual'):
        append_skip_log(job, outcome, reason)

    # 3b. Always: record in apply_queue so job_selector excludes in future sessions
    _record_apply_queue(db, job, outcome, reason, rank, session_id)

    # 4. If submitted: CRM insert
    if outcome == 'submitted':
        try:
            app_id = db.create_application_from_auto_apply(job)
            if app_id:
                db.client.table('activity_log').insert({
                    'application_id': app_id,
                    'activity_type': 'status_change',
                    'description': 'Auto-applied via Path B orchestrator',
                }).execute()
                print(f'  CRM: Application created (app_id: {app_id})')
            else:
                print('  CRM: WARNING — application insert returned None')
        except Exception as e:
            logger.error(f'CRM insert failed: {e}')
            print(f'  CRM: ERROR — {e}')

    # 5. If hidden: DB update
    if outcome == 'hidden':
        try:
            db.client.table('jobs').update(
                {'is_hidden': True}
            ).eq('id', job['id']).execute()
        except Exception as e:
            logger.error(f'Failed to hide job {job.get("id")}: {e}')

    # 6. If essays were encountered: append to free_response_log
    if essay_qa:
        job['_outcome'] = outcome
        append_free_response_log(job, essay_qa)


# ---------------------------------------------------------------------------
# Step-mode ASSESS (LLM-only, no browser)
# ---------------------------------------------------------------------------


def _step_assess(
    job: dict,
    company: str,
    title: str,
    location: str,
    coverage: Any,
    rank: int,
) -> tuple[str, str]:
    """Run prefilter-pass jobs through the JD assessor and pause for user input.

    No browser involved — uses JD text from DB + Sonnet LLM call.

    Returns:
        (outcome, reason) — e.g. ('hidden', 'Assess: ...') or ('pass', 'User approved')
    """
    from src.apply.jd_assessor import assess_jd

    jd_text = job.get('description_full') or ''
    word_count = len(jd_text.split()) if jd_text else 0

    if word_count < 20:
        print(f'  JD: {word_count} words — too short for assess')
        if os.environ.get('PATH_B_IPC'):
            print(f'  [AUTO] No JD — routing to manual')
            return ('manual', 'No JD text available')
        user_input = input('  [STEP] No JD. (s=skip, p=pass anyway, q=quit): ').strip().lower()
        if user_input == 'q':
            return ('quit', '')
        if user_input == 'p':
            return ('skipped', 'Step mode — user passed (no JD)')
        return ('manual', 'No JD text available')

    # Salary from DB
    salary_info = ''
    db_salary_max = job.get('salary_max')
    db_salary_min = job.get('salary_min')
    if db_salary_max:
        salary_info = f'${db_salary_min:,} - ${db_salary_max:,}' if db_salary_min else f'up to ${db_salary_max:,}'

    # Also extract from JD text
    jd_salaries = extract_salaries_from_text(jd_text)
    if jd_salaries:
        if len(jd_salaries) >= 2:
            salary_info = f'${min(jd_salaries):,} - ${max(jd_salaries):,}'
        else:
            salary_info = f'${jd_salaries[0]:,}'

    coverage_num = float(coverage) if coverage and coverage != '?' else 0
    location_bucket = job.get('_location_bucket') or ''

    try:
        assess_result = assess_jd(
            title=title,
            company=company,
            location=location,
            jd_text=jd_text,
            salary_info=salary_info,
            coverage=coverage_num,
            location_bucket=location_bucket,
        )
    except Exception as e:
        logger.error(f'ASSESS failed: {e}')
        print(f'  Assess: ERROR — {e}')
        assess_result = {'decision': 'ERROR', 'reason': str(e)}

    decision = assess_result.get('decision', 'MANUAL')
    assess_reason = assess_result.get('reason', '')
    jd_salary = assess_result.get('salary_from_jd', '')

    print(f'  Assess: {decision} — {assess_reason}')
    if jd_salary:
        print(f'  Salary (from JD): {jd_salary}')
    if salary_info and not jd_salary:
        print(f'  Salary (DB): {salary_info}')

    # Show JD snippet for context
    jd_preview = jd_text[:500].replace('\n', ' ').strip()
    print(f'  JD preview: {jd_preview}...')

    url = job.get('canonical_url') or job.get('outbound_url') or ''
    if url:
        print(f'  URL: {url}')

    # In IPC mode (non-interactive):
    # PROCEED → auto-accept, hand off to browser
    # HIDE → auto-accept, hide job
    # MANUAL → escalate via IPC so user can decide
    interactive = not os.environ.get('PATH_B_IPC')
    if not interactive:
        if decision == 'HIDE':
            print(f'  [AUTO] Accepting HIDE')
            return ('hidden', f'Assess: {assess_reason}')
        if decision == 'PROCEED':
            print(f'  [AUTO] Accepting PROCEED')
            return ('proceed', f'Assess: {assess_reason}')
        # MANUAL — escalate to Claude Code for user decision
        print(f'  [IPC] Escalating MANUAL to user for review...')
        sys.stdout.flush()
        ipc_request = {
            'id': f'assess_{rank}',
            'type': 'assess_review',
            'job': {
                'rank': rank,
                'company': company,
                'title': title,
                'location': location,
                'coverage': coverage,
                'url': url,
                'assess_decision': decision,
                'assess_reason': assess_reason,
                'jd_salary': jd_salary or salary_info or '',
            },
        }
        write_request(ipc_request)
        try:
            response = poll_response(timeout_seconds=7200, interval=3.0,
                                     expected_id=ipc_request['id'])
            action = response.get('action', 'skip')
            print(f'  IPC assess response: action={action}')
            sys.stdout.flush()
            if action == 'proceed':
                return ('proceed', f'User overrode MANUAL to PROCEED')
            if action == 'hide':
                return ('hidden', f'User hid during assess review')
            return ('manual', f'User confirmed MANUAL: {assess_reason}')
        except TimeoutError:
            print(f'  IPC TIMEOUT on assess review — defaulting to manual')
            return ('manual', f'Assess (IPC timeout): {assess_reason}')

    # Interactive mode: pause for user decision
    prompt_str = (
        f'  [STEP] Assess says {decision}. '
        f'(y=accept, n=override to PASS, h=hide, s=skip, q=quit): '
    )
    user_input = input(prompt_str).strip().lower()

    if user_input == 'q':
        return ('quit', '')
    if user_input == 'y':
        # Accept the LLM decision
        if decision == 'HIDE':
            return ('hidden', f'Assess: {assess_reason}')
        if decision == 'MANUAL':
            return ('manual', f'Assess: {assess_reason}')
        # PROCEED — hand off to browser phases (or log in dry-run)
        return ('proceed', f'Assess: {assess_reason}')
    if user_input == 'n':
        print(f'  [STEP] Overriding assess — marking as PROCEED')
        return ('proceed', f'User overrode {decision} to PROCEED')
    if user_input == 'h':
        return ('hidden', f'User hid in step mode (assess said {decision})')
    if user_input == 's':
        return ('skipped', f'User skipped in step mode (assess said {decision})')

    # Default: accept
    if decision == 'HIDE':
        return ('hidden', f'Assess: {assess_reason}')
    if decision == 'MANUAL':
        return ('manual', f'Assess: {assess_reason}')
    return ('skipped', f'Step dry-run — passed assess ({assess_reason})')


# ---------------------------------------------------------------------------
# Phase pipeline: NAVIGATE through SUBMIT
# ---------------------------------------------------------------------------

async def _run_phases(
    job: dict,
    rank: int,
    state: dict,
    db: Any,
    company: str,
    title: str,
    location: str,
    coverage: Any,
    ats: str,
    dry_submit: bool,
    is_shutdown: Any,
) -> dict:
    """Execute NAVIGATE through SUBMIT phases for a single job.

    Returns:
        {"outcome": str, "reason": str, "essay_qa": list|None}
    """
    # Import browser/LLM modules lazily to avoid import errors in dry-run
    from src.apply.form_filler import FormFiller
    from src.apply.answer_profile import classify_questions, match_answer, PROFILE
    from src.apply.jd_assessor import assess_jd
    from src.apply.field_resolver import resolve_unknown_field, draft_short_essay
    from src.apply.validator import validate_fields

    ff = FormFiller()
    essay_qa: list[dict] = []

    try:
        # -----------------------------------------------------------
        # NAVIGATE
        # -----------------------------------------------------------
        url = job.get('canonical_url') or job.get('outbound_url') or ''
        if not url:
            print('  Navigate: NO URL')
            return {'outcome': 'manual', 'reason': 'No application URL', 'essay_qa': None}

        nav_result = await ff.navigate(url)
        if not nav_result['success']:
            error_msg = nav_result.get('error', 'navigation failed')
            # Dead link detection
            error_lower = error_msg.lower()
            nav_url = (nav_result.get('url') or '').lower()
            is_dead = any(p in error_lower or p in nav_url for p in [
                '404', 'not found', '?error=true', 'page not found',
            ])
            if is_dead:
                print(f'  Navigate: DEAD LINK — {error_msg}')
                return {'outcome': 'hidden', 'reason': f'Dead link — verified ({error_msg})', 'essay_qa': None}
            print(f'  Navigate: FAIL — {error_msg}')
            return {'outcome': 'manual', 'reason': f'Navigation failed: {error_msg}', 'essay_qa': None}

        # Check final URL for dead-link patterns
        final_url = (nav_result.get('url') or '').lower()
        final_title = (nav_result.get('title') or '').lower()
        if any(p in final_url for p in ['?error=true', '/404', '/not-found']):
            print(f'  Navigate: DEAD LINK (URL pattern) — {final_url}')
            return {'outcome': 'hidden', 'reason': f'Dead link — verified (redirect to {final_url})', 'essay_qa': None}
        if 'not found' in final_title or '404' in final_title:
            print(f'  Navigate: DEAD LINK (title) — {final_title}')
            return {'outcome': 'hidden', 'reason': f'Dead link — verified (page title: {final_title})', 'essay_qa': None}

        print(f'  Navigate: OK — {nav_result.get("title", "")[:60]}')

        if is_shutdown():
            return {'outcome': 'skipped', 'reason': 'Shutdown requested', 'essay_qa': None}

        # -----------------------------------------------------------
        # READ_JD
        # -----------------------------------------------------------
        jd_text = job.get('description_full') or ''
        jd_source = 'from DB'
        if not jd_text:
            try:
                jd_text = await ff._page.evaluate('() => document.body.innerText')
                jd_source = 'from page'
            except Exception:
                jd_text = ''
                jd_source = 'unavailable'

        word_count = len(jd_text.split()) if jd_text else 0
        print(f'  JD: {word_count} words ({jd_source})')

        if word_count < 20:
            print('  JD: too short, routing to manual pile')
            return {'outcome': 'manual', 'reason': 'No JD text available', 'essay_qa': None}

        # Salary extraction from JD text
        salary_info = ''
        jd_salaries = extract_salaries_from_text(jd_text)
        if jd_salaries:
            if len(jd_salaries) >= 2:
                salary_info = f'${min(jd_salaries):,} - ${max(jd_salaries):,}'
            else:
                salary_info = f'${jd_salaries[0]:,}'
            # Post-extract salary gate
            bucket = job.get('_location_bucket') or ''
            floor = SALARY_FLOORS.get(bucket, 175_000)
            top_salary = max(jd_salaries)
            if top_salary < floor:
                print(f'  JD salary: {salary_info} — below ${floor:,} floor for {bucket} — HIDE')
                return {
                    'outcome': 'hidden',
                    'reason': f'JD salary top ${top_salary:,} below ${floor:,} {bucket} floor',
                    'essay_qa': None,
                }
            print(f'  JD salary: {salary_info}')

        # Also include DB salary info if available
        db_salary_max = job.get('salary_max')
        db_salary_min = job.get('salary_min')
        if db_salary_max and not salary_info:
            if db_salary_min:
                salary_info = f'${db_salary_min:,} - ${db_salary_max:,}'
            else:
                salary_info = f'up to ${db_salary_max:,}'

        if is_shutdown():
            return {'outcome': 'skipped', 'reason': 'Shutdown requested', 'essay_qa': None}

        # -----------------------------------------------------------
        # ASSESS (LLM call)
        # -----------------------------------------------------------
        _skip_assess = os.environ.get('PATH_B_SKIP_ASSESS')
        if _skip_assess:
            print('  Assess: SKIPPED (PATH_B_SKIP_ASSESS set) — auto-PROCEED')
        else:
            try:
                coverage_num = float(coverage) if coverage and coverage != '?' else 0
                location_bucket = job.get('_location_bucket') or ''
                assess_result = assess_jd(
                    title=title,
                    company=company,
                    location=location,
                    jd_text=jd_text,
                    salary_info=salary_info,
                    coverage=coverage_num,
                    location_bucket=location_bucket,
                )
                decision = assess_result.get('decision', 'MANUAL')
                assess_reason = assess_result.get('reason', '')
                print(f'  Assess: {decision} — {assess_reason}')

                if decision == 'HIDE':
                    return {'outcome': 'hidden', 'reason': f'Assess: {assess_reason}', 'essay_qa': None}
                if decision == 'MANUAL':
                    return {'outcome': 'manual', 'reason': f'Assess: {assess_reason}', 'essay_qa': None}
            except Exception as e:
                logger.error(f'ASSESS failed: {e}')
                print(f'  Assess: ERROR — {e}, routing to manual')
                return {'outcome': 'manual', 'reason': f'Assess error: {e}', 'essay_qa': None}

        if is_shutdown():
            return {'outcome': 'skipped', 'reason': 'Shutdown requested', 'essay_qa': None}

        # -----------------------------------------------------------
        # OPEN_FORM
        # -----------------------------------------------------------
        page = ff._page
        ats_lower = (job.get('_ats_provider') or '').lower()
        try:
            # OPEN_FORM via LLM subagent (ATS-agnostic)
            from src.apply.llm_client import call_llm
            open_result = call_llm(
                system=OPEN_FORM_PROMPT,
                user_message=f"Job URL: {url}\nATS: {ats_lower or 'unknown'}\nCompany: {company}\nRole: {title}",
                model="sonnet",
                max_tokens=500,
            )
            status = open_result.get('status', 'error')
            details = open_result.get('details', '')
            print(f'  Form: {status} — {details}' if details else f'  Form: {status}')

            if status == 'multi_page':
                return {'outcome': 'manual', 'reason': f'Multi-page form: {details}', 'essay_qa': None}
            elif status == 'error':
                return {'outcome': 'manual', 'reason': f'OPEN_FORM error: {details}', 'essay_qa': None}
            elif status == 'captcha':
                # Handled by existing CAPTCHA detection block below
                pass
            # status == 'form_open' falls through to SCAN

        except Exception as e:
            logger.error(f'OPEN_FORM subagent failed: {e}')
            print(f'  Form: subagent FAIL — {e}')
            return {'outcome': 'manual', 'reason': f'Could not open form: {e}', 'essay_qa': None}

        # CAPTCHA detection
        try:
            page_text_lower = (await page.evaluate(
                '() => document.body.innerText.substring(0, 5000)'
            )).lower()
            has_captcha = any(kw in page_text_lower for kw in [
                'captcha', 'recaptcha', 'hcaptcha', 'verify you are human',
            ])
            # Also check for captcha iframes
            if not has_captcha:
                captcha_iframe = page.locator(
                    'iframe[src*="captcha"], iframe[src*="recaptcha"], '
                    'iframe[src*="hcaptcha"]'
                )
                has_captcha = await ff._safe_visible(captcha_iframe, timeout=1000)

            if has_captcha:
                if _use_ipc():
                    print('  CAPTCHA detected — escalating to parent via IPC')
                    ss_path = await ff.screenshot('captcha')
                    write_request({
                        'id': f'captcha_{rank}',
                        'type': 'escalation',
                        'reason': 'CAPTCHA detected after clicking Apply',
                        'job': {'company': company, 'title': title, 'rank': rank},
                        'context': f'{ats_lower or "unknown"} form, CAPTCHA visible',
                        'screenshot_path': ss_path,
                    })
                    try:
                        poll_response(timeout_seconds=300, interval=3.0)
                    except TimeoutError:
                        return {
                            'outcome': 'manual',
                            'reason': 'CAPTCHA escalation timed out',
                            'essay_qa': None,
                        }
                else:
                    print('  CAPTCHA detected. Solve in browser, then press Enter.')
                    input('  Press Enter to continue after solving CAPTCHA...')
        except Exception:
            pass  # Non-fatal, continue

        if is_shutdown():
            return {'outcome': 'skipped', 'reason': 'Shutdown requested', 'essay_qa': None}

        # -----------------------------------------------------------
        # SCAN
        # -----------------------------------------------------------
        try:
            fields = await ff.scan_fields()
        except Exception as e:
            logger.error(f'SCAN failed: {e}')
            print(f'  Scan: FAIL — {e}')
            return {'outcome': 'manual', 'reason': f'Scan failed: {e}', 'essay_qa': None}

        # Build questions list for classification
        questions = [
            {'id': f.get('id', ''), 'text': f.get('label', '')}
            for f in fields
            if f.get('label') and f.get('id')
        ]
        classification = classify_questions(questions)

        n_auto = len(classification['auto'])
        n_flag = len(classification['flag'])
        n_ask = len(classification['ask'])
        n_unknown = len(classification['unknown'])

        # Count essay fields (textareas)
        essay_fields = [
            f for f in fields
            if f.get('field_type') in ('textarea',) and f.get('label')
        ]
        n_essays = len(essay_fields)

        print(f'  Scan: {len(fields)} fields — '
              f'{n_auto} auto, {n_flag} flag, {n_unknown} unknown, '
              f'{n_essays} essays')

        # Complexity gate
        # Cover letter detection
        has_cover_letter = any(
            'cover letter' in (f.get('label') or '').lower()
            for f in fields
        )
        if has_cover_letter:
            print('  Scan: Cover letter required — routing to manual')
            return {'outcome': 'manual', 'reason': 'Cover letter field detected', 'essay_qa': None}

        if n_unknown + n_ask > 5:
            print(f'  Scan: Too many unknowns ({n_unknown + n_ask}) — routing to manual')
            return {
                'outcome': 'manual',
                'reason': f'Too complex: {n_unknown} unknown + {n_ask} ask-user fields',
                'essay_qa': None,
            }

        if n_essays > 2:
            print(f'  Scan: {n_essays} essay fields — too many, routing to manual')
            return {'outcome': 'manual', 'reason': f'{n_essays} essay fields (>2)', 'essay_qa': None}

        if is_shutdown():
            return {'outcome': 'skipped', 'reason': 'Shutdown requested', 'essay_qa': None}

        # -----------------------------------------------------------
        # FILL
        # -----------------------------------------------------------
        flagged_fields: list[dict] = []  # fields needing REVIEW
        fill_count = 0

        # Upload resume first
        project_root = Path(__file__).resolve().parents[2]
        resume_path = project_root / 'resume.pdf'  # CUSTOMIZE: update with your resume filename
        if resume_path.exists():
            resume_result = await ff.upload_resume(str(resume_path))
            if resume_result.success:
                fill_count += 1
                print(f'  Fill: Resume uploaded ({resume_result.value_set})')
            else:
                print(f'  Fill: Resume upload note — {resume_result.error}')
        else:
            print(f'  Fill: Resume file not found at {resume_path}')

        # Auto-answerable fields from classification
        for item in classification['auto']:
            fid = item['id']
            answer = item['match']['answer']
            if answer is None:
                continue
            # Find the field to determine type
            field_info = next((f for f in fields if f.get('id') == fid), None)
            if field_info and field_info.get('field_type') == 'combobox':
                result = await ff.fill_react_select(fid, answer)
            else:
                result = await ff.fill_text(fid, str(answer))
            if result.success:
                fill_count += 1

        # Flagged fields (medium confidence) — fill but mark for REVIEW
        for item in classification['flag']:
            fid = item['id']
            answer = item['match']['answer']
            if answer is None:
                flagged_fields.append({
                    'id': fid,
                    'text': item['text'],
                    'proposed': '(no answer)',
                    'reasoning': item['match']['reasoning'],
                    'source': 'pattern_match',
                })
                continue
            field_info = next((f for f in fields if f.get('id') == fid), None)
            if field_info and field_info.get('field_type') == 'combobox':
                result = await ff.fill_react_select(fid, answer)
            else:
                result = await ff.fill_text(fid, str(answer))
            if result.success:
                fill_count += 1
            flagged_fields.append({
                'id': fid,
                'text': item['text'],
                'proposed': str(answer),
                'reasoning': item['match']['reasoning'],
                'source': 'pattern_match',
            })

        # Unknown fields — resolve via LLM
        for item in classification['unknown']:
            fid = item['id']
            question_text = item['text']
            field_info = next((f for f in fields if f.get('id') == fid), None)
            field_type = field_info.get('field_type', 'text') if field_info else 'text'

            # Get dropdown options if applicable
            options = None
            if field_type == 'combobox' and field_info:
                try:
                    options = await ff.list_options(fid)
                except Exception:
                    options = None

            try:
                resolved = resolve_unknown_field(
                    question_text=question_text,
                    field_type=field_type,
                    options=options,
                    jd_context=jd_text[:2000],
                )
                answer = resolved.get('answer', '')
                confidence = resolved.get('confidence', 'low')
                reasoning = resolved.get('reasoning', '')

                if answer:
                    if field_type == 'combobox':
                        result = await ff.fill_react_select(fid, answer)
                    else:
                        result = await ff.fill_text(fid, answer)
                    if result.success:
                        fill_count += 1

                # Low/medium confidence → flag for REVIEW
                if confidence != 'high':
                    flagged_fields.append({
                        'id': fid,
                        'text': question_text,
                        'proposed': answer,
                        'reasoning': reasoning,
                        'source': 'llm_resolve',
                    })
            except Exception as e:
                logger.warning(f'Field resolve failed for {fid}: {e}')
                flagged_fields.append({
                    'id': fid,
                    'text': question_text,
                    'proposed': '',
                    'reasoning': f'LLM resolve error: {e}',
                    'source': 'error',
                })

        # Ask-user fields — these had pattern matches that returned None answer
        for item in classification['ask']:
            fid = item['id']
            question_text = item['text']
            reasoning = item['match']['reasoning'] if item.get('match') else 'No match'
            flagged_fields.append({
                'id': fid,
                'text': question_text,
                'proposed': '',
                'reasoning': reasoning,
                'source': 'ask_user',
            })

        # Short essays (textareas) — draft via LLM
        for ef in essay_fields:
            fid = ef.get('id', '')
            question_text = ef.get('label', '')
            if not fid or not question_text:
                continue
            try:
                draft_result = draft_short_essay(
                    question_text=question_text,
                    company=company,
                    title=title,
                    jd_context=jd_text[:3000],
                )
                draft = draft_result.get('draft', '')
                source = draft_result.get('source', 'original')
                category = draft_result.get('category', 'unknown')

                if draft:
                    result = await ff.fill_text(fid, draft)
                    if result.success:
                        fill_count += 1

                # Always flag essays for REVIEW
                flagged_fields.append({
                    'id': fid,
                    'text': question_text,
                    'proposed': draft,
                    'reasoning': f'Essay draft ({source}, {category})',
                    'source': 'essay_draft',
                    'is_essay': True,
                })

                # Track for free_response_log
                essay_qa.append({
                    'question': question_text,
                    'required': ef.get('required', False),
                    'status': 'Drafted',
                    'source': f'LLM ({source})',
                    'answer': draft,
                })
            except Exception as e:
                logger.warning(f'Essay draft failed for {fid}: {e}')
                essay_qa.append({
                    'question': question_text,
                    'required': ef.get('required', False),
                    'status': 'Error',
                    'source': f'Error: {e}',
                    'answer': '',
                })

        # Fix name casing and check checkboxes
        await ff.fix_name_casing()
        await ff.check_checkboxes()

        print(f'  Fill: {fill_count}/{len(fields)} complete')

        if is_shutdown():
            return {'outcome': 'skipped', 'reason': 'Shutdown requested', 'essay_qa': essay_qa}

        # -----------------------------------------------------------
        # REVIEW (IPC or terminal UI, mandatory)
        # -----------------------------------------------------------
        # Re-scan fields after fill to get current values
        try:
            fields_after = await ff.scan_fields()
        except Exception:
            fields_after = fields

        flagged_ids = {ff_item['id'] for ff_item in flagged_fields}
        _print_field_table(fields_after, company, title, flagged_ids)

        if _use_ipc():
            # --- IPC path: send review request to parent session ---
            ss_path = await ff.screenshot('review')
            review_fields = [
                {
                    'idx': i + 1,
                    'label': f.get('label', ''),
                    'value': f.get('value', ''),
                    'id': f.get('id', ''),
                    'status': 'flag' if f.get('id') in flagged_ids else 'ok',
                }
                for i, f in enumerate(fields_after)
            ]
            write_request({
                'id': f'review_{rank}',
                'type': 'review',
                'job': {'company': company, 'title': title, 'rank': rank},
                'fields': review_fields,
                'essays': essay_qa,
                'flagged': [
                    {
                        'id': ff_item['id'],
                        'text': ff_item['text'],
                        'proposed': ff_item['proposed'],
                        'reasoning': ff_item['reasoning'],
                        'is_essay': ff_item.get('is_essay', False),
                    }
                    for ff_item in flagged_fields
                ],
                'validator_result': None,
                'screenshot_path': ss_path,
            })
            try:
                response = poll_response(timeout_seconds=300, interval=2.0)
            except TimeoutError:
                print('  REVIEW: Timed out waiting for parent response')
                return {'outcome': 'manual', 'reason': 'Review timeout (no parent response)', 'essay_qa': essay_qa}

            if response.get('action') == 'skip':
                print('  REVIEW: Parent skipped job')
                return {'outcome': 'manual', 'reason': 'User skipped during REVIEW (IPC)', 'essay_qa': essay_qa}

            # Apply any field edits from parent
            for field_id, new_value in response.get('field_edits', {}).items():
                if new_value:
                    await ff.fill_text(field_id, new_value)
                    for eq in essay_qa:
                        if eq.get('field_id') == field_id:
                            eq['answer'] = new_value
                            eq['status'] = 'Edited by user (IPC)'
                            eq['source'] = 'User edit'

            # Apply essay edits
            for field_id, new_text in response.get('essay_edits', {}).items():
                if new_text:
                    await ff.fill_text(field_id, new_text)
                    for eq in essay_qa:
                        if eq.get('field_id') == field_id:
                            eq['answer'] = new_text
                            eq['status'] = 'Edited by user (IPC)'
                            eq['source'] = 'User edit'

            print('  REVIEW: Approved via IPC')

        else:
            # --- Terminal path: interactive input() ---
            for ff_item in flagged_fields:
                is_essay = ff_item.get('is_essay', False)
                label = 'Essay' if is_essay else 'Field'

                print(f'  {label}: "{ff_item["text"]}"')
                if ff_item['proposed']:
                    display = ff_item['proposed']
                    if len(display) > 200:
                        display = display[:200] + '...'
                    print(f'     Proposed: {display}')
                print(f'     Reason: {ff_item["reasoning"]}')

                choice = input('     [a]ccept / [e]dit / [s]kip job > ').strip().lower()

                if choice == 's':
                    print('  REVIEW: User skipped job')
                    return {'outcome': 'manual', 'reason': 'User skipped during REVIEW', 'essay_qa': essay_qa}
                elif choice == 'e':
                    if is_essay:
                        print('     Enter your essay (end with a blank line):')
                        lines = []
                        while True:
                            line = input('     ')
                            if not line:
                                break
                            lines.append(line)
                        new_value = '\n'.join(lines)
                    else:
                        new_value = input('     Your answer: ').strip()
                    if new_value:
                        await ff.fill_text(ff_item['id'], new_value)
                        for eq in essay_qa:
                            if eq['question'] == ff_item['text']:
                                eq['answer'] = new_value
                                eq['status'] = 'Edited by user'
                                eq['source'] = 'User edit'
                else:
                    # Accept — update essay status
                    for eq in essay_qa:
                        if eq['question'] == ff_item['text']:
                            eq['status'] = 'Accepted'

        if is_shutdown():
            return {'outcome': 'skipped', 'reason': 'Shutdown requested', 'essay_qa': essay_qa}

        # -----------------------------------------------------------
        # VALIDATE (mandatory, deterministic)
        # -----------------------------------------------------------
        try:
            fields_now = await ff.scan_fields()
        except Exception:
            fields_now = fields_after

        val_result = validate_fields(fields_now, job)

        # Log validator run unconditionally
        append_validator_log(job, {
            'passed': val_result.passed,
            'issues': [
                {
                    'category': iss.category,
                    'message': iss.message,
                    'severity': iss.severity,
                }
                for iss in val_result.issues
            ],
            'fields_checked': val_result.fields_checked,
        })

        if not val_result.passed:
            blockers = [iss for iss in val_result.issues if iss.severity == 'block']
            print(f'  Validate: BLOCK — {len(blockers)} issue(s):')
            for iss in blockers:
                print(f'    [{iss.category}] {iss.message}')

            # Try auto-fix for simple issues (zip, name casing, LinkedIn URL prefix)
            fixable = False
            for iss in blockers:
                if iss.category == 'zip' and iss.field_id:
                    await ff.fill_text(iss.field_id, '00000')
                    fixable = True
                elif iss.category == 'identity' and 'first name' in iss.message.lower():
                    await ff.fix_name_casing()
                    fixable = True
                elif iss.category == 'url' and 'linkedin' in iss.message.lower() and iss.field_id:
                    current_val = next(
                        (f.get('value', '') for f in fields_now if f.get('id') == iss.field_id),
                        '',
                    )
                    if current_val and not current_val.startswith('https://'):
                        await ff.fill_text(iss.field_id, 'https://' + current_val.lstrip('http://'))
                        fixable = True

            if fixable:
                # Re-validate once
                try:
                    fields_retry = await ff.scan_fields()
                except Exception:
                    fields_retry = fields_now
                val_result2 = validate_fields(fields_retry, job)
                append_validator_log(job, {
                    'passed': val_result2.passed,
                    'issues': [
                        {'category': i.category, 'message': i.message, 'severity': i.severity}
                        for i in val_result2.issues
                    ],
                    'fields_checked': val_result2.fields_checked,
                })
                if val_result2.passed:
                    print('  Validate: PASS after auto-fix')
                else:
                    print('  Validate: BLOCK persists after auto-fix — routing to manual')
                    return {
                        'outcome': 'manual',
                        'reason': 'Validation blocked (unfixable)',
                        'essay_qa': essay_qa,
                    }
            else:
                print('  Validate: BLOCK (no auto-fix available) — routing to manual')
                return {
                    'outcome': 'manual',
                    'reason': f'Validation blocked: {blockers[0].message}',
                    'essay_qa': essay_qa,
                }
        else:
            print(f'  Validate: PASS ({val_result.fields_checked} fields, '
                  f'{len(val_result.issues)} issues)')

        if is_shutdown():
            return {'outcome': 'skipped', 'reason': 'Shutdown requested', 'essay_qa': essay_qa}

        # -----------------------------------------------------------
        # CONFIRM (IPC or terminal UI, mandatory)
        # -----------------------------------------------------------
        # Re-scan for final summary
        try:
            fields_final = await ff.scan_fields()
        except Exception:
            fields_final = fields_now

        print('\n  === PRE-SUBMIT SUMMARY ===')
        _print_field_table(fields_final, company, title)

        if dry_submit:
            print('  [DRY-SUBMIT] Would click submit here')
            return {'outcome': 'skipped', 'reason': 'Dry-submit mode (form filled, not submitted)', 'essay_qa': essay_qa}

        if _use_ipc():
            # --- IPC path: send confirm request to parent session ---
            ss_path = await ff.screenshot('confirm')
            confirm_fields = [
                {
                    'idx': i + 1,
                    'label': f.get('label', ''),
                    'value': f.get('value', ''),
                    'id': f.get('id', ''),
                }
                for i, f in enumerate(fields_final)
            ]
            write_request({
                'id': f'confirm_{rank}',
                'type': 'confirm',
                'job': {'company': company, 'title': title, 'rank': rank},
                'fields': confirm_fields,
                'validator_result': {
                    'passed': val_result.passed,
                    'issues': [
                        {'category': iss.category, 'message': iss.message, 'severity': iss.severity}
                        for iss in val_result.issues
                    ],
                    'fields_checked': val_result.fields_checked,
                },
                'screenshot_path': ss_path,
            })
            try:
                response = poll_response(timeout_seconds=300, interval=2.0)
            except TimeoutError:
                print('  CONFIRM: Timed out waiting for parent response')
                return {'outcome': 'manual', 'reason': 'Confirm timeout (no parent response)', 'essay_qa': essay_qa}

            if not response.get('approved'):
                print('  CONFIRM: Parent declined')
                return {'outcome': 'manual', 'reason': 'User declined at CONFIRM (IPC)', 'essay_qa': essay_qa}

            print('  CONFIRM: Approved via IPC')

        else:
            # --- Terminal path: interactive input() ---
            while True:
                answer = input('  Submit? [y/n/inspect]: ').strip().lower()
                if answer == 'n':
                    print('  CONFIRM: User declined')
                    return {'outcome': 'manual', 'reason': 'User declined at CONFIRM', 'essay_qa': essay_qa}
                elif answer == 'inspect':
                    ss_path = await ff.screenshot('pre_submit')
                    print(f'  Screenshot saved: {ss_path}')
                    continue
                elif answer == 'y':
                    break
                else:
                    print('  Enter y, n, or inspect')

        if is_shutdown():
            return {'outcome': 'skipped', 'reason': 'Shutdown requested', 'essay_qa': essay_qa}

        # -----------------------------------------------------------
        # SUBMIT
        # -----------------------------------------------------------
        try:
            submit_result = await ff.click_submit()
        except Exception as e:
            logger.error(f'SUBMIT exception: {e}')
            submit_result = {
                'success': False,
                'errors': [str(e)],
                'screenshot': '',
                'confirmation_text': '',
                'url': '',
            }

        if submit_result.get('success'):
            confirmation = submit_result.get('confirmation_text', '')
            print(f'  Submit: SUCCESS — "{confirmation}" detected')
            if submit_result.get('screenshot'):
                print(f'    Screenshot: {submit_result["screenshot"]}')
            return {'outcome': 'submitted', 'reason': confirmation or 'Submit success', 'essay_qa': essay_qa}
        else:
            errors = submit_result.get('errors', [])
            print(f'  Submit: FAIL — errors: {errors}')
            if submit_result.get('screenshot'):
                print(f'    Screenshot: {submit_result["screenshot"]}')

            if _use_ipc():
                # IPC: auto-skip on submit failure (parent will see in session summary)
                return {'outcome': 'manual', 'reason': f'Submit failed: {errors}', 'essay_qa': essay_qa}
            else:
                retry = input('  [r]etry / [s]kip: ').strip().lower()
                if retry == 'r':
                    try:
                        submit_result2 = await ff.click_submit()
                    except Exception as e2:
                        submit_result2 = {'success': False, 'errors': [str(e2)]}

                    if submit_result2.get('success'):
                        confirmation = submit_result2.get('confirmation_text', '')
                        print(f'  Submit (retry): SUCCESS — "{confirmation}"')
                        return {'outcome': 'submitted', 'reason': f'Retry success: {confirmation}', 'essay_qa': essay_qa}
                    else:
                        print(f'  Submit (retry): FAIL — {submit_result2.get("errors", [])}')
                        return {'outcome': 'manual', 'reason': f'Submit failed twice: {errors}', 'essay_qa': essay_qa}
                else:
                    return {'outcome': 'manual', 'reason': f'Submit failed: {errors}', 'essay_qa': essay_qa}

    except Exception as e:
        logger.error(f'Phase pipeline error: {e}', exc_info=True)
        print(f'  ERROR: {e}')
        return {'outcome': 'manual', 'reason': f'Unexpected error: {e}', 'essay_qa': essay_qa}
    finally:
        # Always disconnect from browser (but never close Chrome)
        try:
            await ff.disconnect()
        except Exception:
            pass

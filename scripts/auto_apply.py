"""Auto-apply to simple resume-drop job applications.

Probes ATS application forms (Greenhouse, Lever) and submits applications
for jobs that only require basic fields (name, email, phone, resume, LinkedIn).

Usage:
    py scripts/auto_apply.py                      # Dry-run (default)
    py scripts/auto_apply.py --execute            # Actually submit
    py scripts/auto_apply.py --probe-only         # Only inspect forms
    py scripts/auto_apply.py --limit 20           # Max 20 jobs
    py scripts/auto_apply.py --min-coverage 60    # Override threshold
    py scripts/auto_apply.py --provider greenhouse # Single ATS only
    py scripts/auto_apply.py --resume path/to.pdf # Override resume
    py scripts/auto_apply.py --execute --headed   # Browser visible for debugging
    py scripts/auto_apply.py --execute --browser-only  # Skip API, go straight to browser
    py scripts/auto_apply.py --execute --dry-submit    # Fill forms but don't click submit
"""

import argparse
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from dotenv import load_dotenv
load_dotenv()

from src.apply.profile import load_profile
from src.apply.job_selector import fetch_eligible_jobs
from src.apply.form_prober import probe_form
from src.apply.submitter import submit_application
from src.storage.supabase_client import SupabaseClient

import logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)-8s %(message)s',
    datefmt='%H:%M:%S',
)
logger = logging.getLogger(__name__)


def main():
    parser = argparse.ArgumentParser(description='Auto-apply to simple job applications')
    parser.add_argument('--execute', action='store_true',
                        help='Actually submit applications (default: dry-run)')
    parser.add_argument('--probe-only', action='store_true',
                        help='Only probe forms, do not submit')
    parser.add_argument('--limit', type=int, default=50,
                        help='Maximum jobs to process (default: 50)')
    parser.add_argument('--min-coverage', type=float, default=50,
                        help='Minimum coverage score (default: 50)')
    parser.add_argument('--provider', choices=['greenhouse'],
                        help='ATS provider (greenhouse only for v2)', default='greenhouse')
    parser.add_argument('--resume', help='Override resume path from profile')
    parser.add_argument('--max-age-days', type=int, default=30,
                        help='Only consider jobs seen in the last N days (default: 30)')
    parser.add_argument('--headed', action='store_true',
                        help='(No-op: Chrome CDP is always headed)')
    parser.add_argument('--browser-only', action='store_true',
                        help='Skip API, go straight to browser for Greenhouse')
    parser.add_argument('--dry-submit', action='store_true',
                        help='Fill forms but do not click submit')
    parser.add_argument('--min-judge-score', choices=['strong_fit', 'good_fit'],
                        default='good_fit',
                        help='Minimum judge verdict (default: good_fit)')
    parser.add_argument('--location', type=str, default=None,
                        help='Comma-separated location buckets (e.g., sf_ny,austin,remote)')
    args = parser.parse_args()

    mode = 'EXECUTE' if args.execute else ('PROBE-ONLY' if args.probe_only else 'DRY-RUN')
    logger.info(f"=== Auto-Apply ({mode}) ===")

    db = SupabaseClient()

    # ── Phase 0: Setup ──────────────────────────────────────────────────
    logger.info("Phase 0: Loading profile...")
    profile = load_profile(db)
    if not profile:
        logger.error("Cannot proceed without a valid applicant profile")
        sys.exit(1)

    # Override resume path if provided
    if args.resume:
        resume_path = os.path.abspath(args.resume)
        if not os.path.isfile(resume_path):
            logger.error(f"Resume file not found: {resume_path}")
            sys.exit(1)
        profile.resume_path = resume_path

    logger.info(f"Profile: {profile.full_name} <{profile.email}>")
    logger.info(f"Resume:  {profile.resume_path}")

    # ── Phase 1: Select ─────────────────────────────────────────────────
    logger.info(f"Phase 1: Selecting eligible jobs (coverage >= {args.min_coverage}%)...")
    # Parse location buckets
    location_buckets = None
    if args.location:
        location_buckets = [b.strip() for b in args.location.split(',') if b.strip()]
        logger.info(f"Location filter: {location_buckets}")

    logger.info(f"Judge score filter: >= {args.min_judge_score}")

    eligible = fetch_eligible_jobs(
        db,
        min_coverage=args.min_coverage,
        limit=args.limit,
        provider_filter=args.provider,
        max_age_days=args.max_age_days,
        min_judge_verdict=args.min_judge_score,
        location_buckets=location_buckets,
    )

    if not eligible:
        logger.info("No eligible jobs found. Nothing to do.")
        return

    # Count by provider
    by_provider = {}
    for job in eligible:
        p = job.get('_ats_provider', 'unknown')
        by_provider[p] = by_provider.get(p, 0) + 1

    provider_summary = ', '.join(f'{c} {p}' for p, c in sorted(by_provider.items()))
    logger.info(f"Found {len(eligible)} eligible jobs ({provider_summary})")

    # Create session
    session_id = db.create_apply_session(len(eligible))
    if not session_id:
        logger.error("Failed to create apply session")
        sys.exit(1)

    # Queue jobs
    queued = db.create_apply_queue_items(session_id, eligible)
    logger.info(f"Queued {queued} jobs in session {session_id}")

    # ── Phase 2: Probe ──────────────────────────────────────────────────
    logger.info("Phase 2: Probing application forms...")
    queue_items = db.get_queue_items(session_id, status='pending')

    stats = {'simple': 0, 'complex': 0, 'unknown': 0, 'error': 0}

    for i, item in enumerate(queue_items):
        provider = item.get('ats_provider', '')
        token = item.get('ats_token', '')
        ats_job_id = item.get('ats_job_id', '')
        job_info = item.get('jobs', {}) or {}
        job_title = job_info.get('title', 'Unknown')
        company = job_info.get('company_name', 'Unknown')

        if not provider or not token or not ats_job_id:
            logger.warning(f"  [{i+1}/{len(queue_items)}] Skip {company} - {job_title}: missing ATS routing")
            db.update_apply_queue_item(item['id'], {
                'form_complexity': 'error',
                'status': 'skipped',
                'error_message': 'Missing ATS routing info',
                'form_probed_at': datetime.now(timezone.utc).isoformat(),
            })
            stats['error'] += 1
            continue

        logger.info(f"  [{i+1}/{len(queue_items)}] Probing {provider}/{token} - {company} - {job_title}")
        probe_result = probe_form(provider, token, ats_job_id)

        # Update queue item
        update = {
            'form_complexity': probe_result.complexity,
            'form_probed_at': datetime.now(timezone.utc).isoformat(),
            'form_fields_json': probe_result.raw_schema,
        }

        if probe_result.complexity != 'simple':
            update['status'] = 'skipped'
            if probe_result.error:
                update['error_message'] = probe_result.error
            logger.info(f"    → {probe_result.complexity}"
                       f"{': ' + probe_result.error if probe_result.error else ''}")
        else:
            logger.info(f"    → simple (ready to submit)")

        db.update_apply_queue_item(item['id'], update)
        stats[probe_result.complexity] += 1

        # Rate limit between probes
        time.sleep(0.5)

    logger.info(f"Probe results: {stats['simple']} simple, {stats['complex']} complex, "
                f"{stats['unknown']} unknown, {stats['error']} errors")

    # Update session skipped count
    db.update_apply_session(session_id, {
        'skipped_count': stats['complex'] + stats['unknown'] + stats['error'],
    })

    if args.probe_only:
        logger.info("Probe-only mode — stopping here.")
        db.update_apply_session(session_id, {
            'status': 'completed',
            'completed_at': datetime.now(timezone.utc).isoformat(),
        })
        return

    if not args.execute:
        # Dry-run summary
        logger.info(f"\n{'='*60}")
        logger.info(f"DRY-RUN: Would apply to {stats['simple']} jobs:")
        simple_items = db.get_queue_items(session_id, form_complexity='simple')
        for item in simple_items:
            job_info = item.get('jobs', {}) or {}
            cov = ''
            for j in eligible:
                if j['id'] == item['job_id']:
                    cov = f" ({j['_coverage']:.0f}% coverage)"
                    break
            logger.info(f"  - {job_info.get('company_name', '?')} — "
                       f"{job_info.get('title', '?')}{cov}")
        logger.info(f"{'='*60}")
        logger.info("Run with --execute to submit applications.")
        db.update_apply_session(session_id, {
            'status': 'completed',
            'completed_at': datetime.now(timezone.utc).isoformat(),
        })
        return

    # ── Phase 3: Submit (API) ────────────────────────────────────────────
    logger.info("Phase 3: Submitting applications (API)...")
    db.update_apply_session(session_id, {
        'status': 'running',
        'started_at': datetime.now(timezone.utc).isoformat(),
    })

    simple_items = db.get_queue_items(session_id, form_complexity='simple')
    # Only pending items (not already submitted)
    simple_items = [item for item in simple_items if item.get('status') == 'pending']

    applied_count = 0
    errored_count = 0
    browser_applied_count = 0

    # In --browser-only mode, send Greenhouse items directly to Phase 3b
    if args.browser_only:
        browser_only_items = [
            item for item in simple_items
            if item.get('ats_provider') == 'greenhouse'
        ]
        # Remove Greenhouse items from API submission list
        simple_items = [
            item for item in simple_items
            if item.get('ats_provider') != 'greenhouse'
        ]
        if browser_only_items:
            logger.info(f"--browser-only: {len(browser_only_items)} Greenhouse jobs "
                       f"sent directly to browser submission")

    for i, item in enumerate(simple_items):
        provider = item.get('ats_provider', '')
        token = item.get('ats_token', '')
        ats_job_id = item.get('ats_job_id', '')
        job_info = item.get('jobs', {}) or {}
        job_title = job_info.get('title', 'Unknown')
        company = job_info.get('company_name', 'Unknown')

        logger.info(f"  [{i+1}/{len(simple_items)}] Submitting to {company} - {job_title}")

        # Mark as submitting
        db.update_apply_queue_item(item['id'], {'status': 'submitting'})

        # Get auto-answerable questions from probe result
        auto_answers = None
        form_fields = item.get('form_fields_json')
        if form_fields and provider == 'greenhouse':
            # Re-parse for auto-answers (stored in probe result)
            from src.apply.form_prober import probe_form as _probe
            # Use cached form_fields_json rather than re-probing
            auto_answers = _extract_auto_answers_from_cache(form_fields)

        result = submit_application(provider, token, ats_job_id, profile, auto_answers)

        if result.success:
            logger.info(f"    -> SUCCESS (confirmation: {result.confirmation_id})")

            # Create CRM application FIRST
            app_id = db.create_application_from_auto_apply(job_info)

            # Update queue item
            db.update_apply_queue_item(item['id'], {
                'status': 'applied',
                'applied_at': datetime.now(timezone.utc).isoformat(),
                'ats_confirmation_id': result.confirmation_id,
            })
            applied_count += 1
        else:
            logger.warning(f"    -> FAILED: {result.error}")

            # Auth errors → skip (don't retry via API)
            status = 'skipped' if 'auth_required' in (result.error or '') else 'errored'

            db.update_apply_queue_item(item['id'], {
                'status': status,
                'error_message': result.error,
            })
            errored_count += 1

        # Rate limit between submissions
        time.sleep(2)

    # ── Phase 3b: Browser fallback for auth_required Greenhouse jobs ──
    # Collect items for browser submission:
    # 1. In --browser-only mode, the items separated above
    # 2. Otherwise, re-fetch skipped items with auth_required error
    if args.browser_only:
        auth_items = browser_only_items
    else:
        # Re-fetch auth_required items from DB (not from filtered simple_items)
        auth_items = db.get_queue_items(session_id, status='skipped')
        auth_items = [
            i for i in auth_items
            if 'auth_required' in (i.get('error_message') or '')
            and i.get('ats_provider') == 'greenhouse'
        ]

    if auth_items:
        logger.info(f"\nPhase 3b: Browser submission for {len(auth_items)} "
                    f"Greenhouse jobs...")

        if args.execute or args.dry_submit:
            import asyncio
            from src.apply.browser_submitter import browser_submit_batch

            browser_results = asyncio.run(
                browser_submit_batch(
                    auth_items, profile,
                    dry_submit=args.dry_submit,
                    auto_answers_extractor=_extract_auto_answers_from_cache,
                )
            )

            for br in browser_results:
                item_id = br.queue_item_id
                # Find the matching queue item for CRM creation
                matching_item = next(
                    (a for a in auth_items if a.get('id') == item_id), None
                )

                if br.success:
                    logger.info(f"    -> BROWSER SUCCESS: {br.confirmation_text or 'confirmed'}")
                    browser_applied_count += 1

                    # Create CRM application
                    if matching_item:
                        job_info = matching_item.get('jobs', {}) or {}
                        db.create_application_from_auto_apply(job_info)

                    # Update queue item
                    db.update_apply_queue_item(item_id, {
                        'status': 'applied',
                        'applied_at': datetime.now(timezone.utc).isoformat(),
                        'submit_method': 'browser',
                        'ats_confirmation_id': br.confirmation_text,
                    })
                elif br.error == 'dry_submit':
                    logger.info(f"    -> DRY-SUBMIT: form filled for {item_id}")
                elif br.error == 'batch_stopped_captcha':
                    logger.warning(f"    -> SKIPPED (batch stopped by CAPTCHA)")
                else:
                    logger.warning(f"    -> BROWSER FAILED: {br.error}")
                    db.update_apply_queue_item(item_id, {
                        'status': 'errored',
                        'error_message': f'browser: {br.error}',
                        'submit_method': 'browser',
                    })
                    errored_count += 1
        else:
            logger.info(f"  (Skipping browser submission in dry-run mode. "
                       f"Use --execute to submit.)")

    total_applied = applied_count + browser_applied_count

    # Final session update
    db.update_apply_session(session_id, {
        'status': 'completed',
        'applied_count': total_applied,
        'errored_count': errored_count,
        'completed_at': datetime.now(timezone.utc).isoformat(),
    })

    logger.info(f"\n{'='*60}")
    logger.info(f"Session complete: {total_applied} applied "
                f"({applied_count} API + {browser_applied_count} browser), "
                f"{errored_count} errors, "
                f"{stats['complex'] + stats['unknown'] + stats['error']} skipped")
    logger.info(f"Session ID: {session_id}")
    logger.info(f"{'='*60}")


def _extract_auto_answers_from_cache(form_fields: dict) -> dict:
    """Extract auto-answerable question responses from cached form probe data."""
    from src.apply.form_prober import _get_auto_answer, _NO_MATCH

    answers = {}
    questions = form_fields.get('questions', [])
    for q in questions:
        label = (q.get('label') or '').strip()
        answer = _get_auto_answer(label)
        if answer is not _NO_MATCH and answer is not None:
            for f in q.get('fields', []):
                if f.get('name'):
                    answers[f['name']] = answer
    return answers


if __name__ == '__main__':
    main()

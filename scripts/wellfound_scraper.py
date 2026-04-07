#!/usr/bin/env python
"""Wellfound authenticated job scraper.

Usage:
    python scripts/wellfound_scraper.py                    # Full run
    python scripts/wellfound_scraper.py --dry-run          # Fetch and display, don't save
    python scripts/wellfound_scraper.py --validate-cookies  # Check cookie validity
    python scripts/wellfound_scraper.py --generate-chrome-prompt  # Print Claude for Chrome prompt
    python scripts/wellfound_scraper.py --ingest-only      # Save raw jobs, skip filtering/scoring
"""

import argparse
import json
import sys
import os

# Add project root to path so imports work
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def parse_args():
    parser = argparse.ArgumentParser(description='Wellfound authenticated job scraper')
    parser.add_argument('--dry-run', action='store_true',
                        help='Fetch jobs, print summary, do not write to DB')
    parser.add_argument('--validate-cookies', action='store_true',
                        help='Check if cookies are valid, exit 0 (valid) or 1 (invalid)')
    parser.add_argument('--generate-chrome-prompt', action='store_true',
                        help='Print Claude for Chrome cookie extraction prompt and exit')
    parser.add_argument('--ingest-only', action='store_true',
                        help='Save raw jobs to DB but skip filtering and scoring')
    parser.add_argument('--refresh-cookies', action='store_true',
                        help='Force interactive cookie refresh before running')
    return parser.parse_args()


def main():
    args = parse_args()

    # --generate-chrome-prompt: print and exit
    if args.generate_chrome_prompt:
        from src.discovery.wellfound_cookies import generate_chrome_prompt
        print(generate_chrome_prompt())
        return

    # Load cookies
    from src.discovery.wellfound_cookies import (
        load_cookies, validate_cookies, interactive_cookie_refresh, save_cookies
    )

    cookies = load_cookies()

    # --refresh-cookies: force refresh
    if args.refresh_cookies or cookies is None:
        if cookies is None:
            print("No cookies found.")
        cookies = interactive_cookie_refresh()
        if cookies is None:
            print("Cookie refresh failed. Exiting.")
            sys.exit(1)
        save_cookies(cookies)

    # Validate cookies
    print("Validating cookies...")
    if not validate_cookies(cookies):
        print("Cookies are expired or invalid.")
        if args.validate_cookies:
            sys.exit(1)
        # Try interactive refresh
        cookies = interactive_cookie_refresh()
        if cookies is None or not validate_cookies(cookies):
            print("Cookie refresh failed. Exiting.")
            sys.exit(1)
        save_cookies(cookies)

    print("Cookies are valid.")
    if args.validate_cookies:
        return

    # Fetch jobs
    from src.discovery.wellfound_graphql import fetch_wellfound_authenticated

    # Try to read search paths from source_parameters (Agent 1's module)
    search_paths = None
    request_delay = None
    try:
        from src.utils.source_parameters import get_param
        search_paths = get_param('wellfound', 'search_paths', default=None)
        request_delay = get_param('wellfound', 'request_delay', default=None)
    except ImportError:
        pass  # Agent 1's module not available yet — use defaults

    print("Fetching Wellfound jobs...")
    jobs = fetch_wellfound_authenticated(
        cookies,
        search_paths=search_paths,
        request_delay=request_delay,
    )

    print(f"Found {len(jobs)} jobs")

    if not jobs:
        print("No jobs found. This might indicate an auth issue or empty search results.")
        return

    # --dry-run: print and exit
    if args.dry_run:
        for job in jobs:
            print(f"  {job.get('title', '?')} @ {job.get('company_name', '?')} — {job.get('apply_url', '?')}")
        print(f"\nTotal: {len(jobs)} jobs (dry run — nothing saved)")
        return

    # === Pipeline integration (Phase 3) ===
    import traceback
    from src.storage.supabase_client import SupabaseClient
    from src.discovery.wellfound_graphql import normalize_for_raw_jobs
    from src.processing.deduplication import deduplicate_jobs
    from src.processing.filters import apply_hard_filters_with_stats
    from src.processing.scoring import score_unscored_jobs_in_db

    db = SupabaseClient()

    # 1. Create pipeline run
    run_id = db.create_pipeline_run()
    print(f"Pipeline run: {run_id}")

    try:
        # 2. Normalize for raw_jobs schema and save
        raw_jobs = normalize_for_raw_jobs(jobs, run_id)
        saved_count = db.save_raw_jobs(run_id, raw_jobs)
        print(f"Saved {saved_count} raw jobs")

        if args.ingest_only:
            # Complete run with basic stats
            stats = {'wellfound_raw': len(raw_jobs), 'wellfound_saved': saved_count}
            source_stats = {'wellfound': {'jobs_found': len(jobs), 'raw_saved': saved_count}}
            db.complete_pipeline_run(run_id, stats, source_stats)
            print(f"Ingest-only complete. Run: {run_id}")
            return

        # 3. Deduplication
        deduped = deduplicate_jobs(jobs)
        print(f"After dedup: {len(deduped)} jobs")

        # 4. Hard filters (location + title two-pass)
        filter_result = apply_hard_filters_with_stats(deduped)
        filtered_jobs = filter_result['passed']
        print(f"After filters: {len(filtered_jobs)} jobs passed")

        # Tag passing jobs so triage can find them
        for job in filtered_jobs:
            job['passes_title_filter'] = True

        # 5. Upsert canonical jobs
        upserted = 0
        for job in filtered_jobs:
            try:
                db.upsert_job(job)
                upserted += 1
            except Exception as e:
                print(f"  Error upserting {job.get('title', '?')}: {e}")
        print(f"Upserted {upserted} canonical jobs")

        # 6. Link raw to canonical
        try:
            db.link_run_raw_to_canonical(run_id)
        except Exception as e:
            print(f"Warning: link_run_raw_to_canonical failed: {e}")

        # 7. Score
        scoring_stats = {}
        try:
            scoring_stats = score_unscored_jobs_in_db(run_id)
            print(f"Scoring complete: {scoring_stats}")
        except Exception as e:
            print(f"Warning: scoring failed: {e}")
            try:
                db.log_pipeline_error(
                    run_id, 'wellfound', 'scoring',
                    'scoring_error', str(e)[:500],
                    None
                )
            except Exception:
                pass

        # 8. Complete run with stats
        stats = {
            'wellfound_raw': len(raw_jobs),
            'wellfound_deduped': len(deduped),
            'wellfound_filtered': len(filtered_jobs),
            'wellfound_upserted': upserted,
        }
        source_stats = {
            'wellfound': {
                'jobs_found': len(jobs),
                'raw_saved': saved_count,
                'after_dedup': len(deduped),
                'after_filter': len(filtered_jobs),
                'upserted': upserted,
            }
        }
        if scoring_stats:
            stats.update(scoring_stats if isinstance(scoring_stats, dict) else {})

        db.complete_pipeline_run(run_id, stats, source_stats)
        print(f"\nWellfound scrape complete!")
        print(f"  Run ID: {run_id}")
        print(f"  Raw: {len(raw_jobs)} | Deduped: {len(deduped)} | Filtered: {len(filtered_jobs)} | Upserted: {upserted}")

    except Exception as e:
        print(f"Pipeline error: {e}")
        try:
            db.log_pipeline_error(
                run_id, 'wellfound', 'pipeline',
                'pipeline_error', str(e)[:500],
                traceback.format_exc()[:2000]
            )
            db.fail_pipeline_run(run_id, str(e))
        except Exception:
            pass
        sys.exit(1)


if __name__ == '__main__':
    main()

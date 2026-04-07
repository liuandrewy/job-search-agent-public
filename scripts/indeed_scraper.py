#!/usr/bin/env python
"""Indeed authenticated job scraper.

Usage:
    python scripts/indeed_scraper.py                    # Full run
    python scripts/indeed_scraper.py --dry-run          # Fetch and display, don't save
    python scripts/indeed_scraper.py --validate-cookies  # Check cookie validity
    python scripts/indeed_scraper.py --refresh-cookies   # Interactive refresh
    python scripts/indeed_scraper.py --generate-chrome-prompt  # Print extraction instructions
"""

import argparse
import sys
import os

# Add project root to path so imports work
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def parse_args():
    parser = argparse.ArgumentParser(description='Indeed authenticated job scraper')
    parser.add_argument('--dry-run', action='store_true',
                        help='Fetch jobs, print summary, do not write to DB')
    parser.add_argument('--validate-cookies', action='store_true',
                        help='Check if cookies are valid, exit 0 (valid) or 1 (invalid)')
    parser.add_argument('--generate-chrome-prompt', action='store_true',
                        help='Print cookie extraction instructions and exit')
    parser.add_argument('--refresh-cookies', action='store_true',
                        help='Force interactive cookie refresh before running')
    return parser.parse_args()


def main():
    args = parse_args()

    # --generate-chrome-prompt: print and exit
    if args.generate_chrome_prompt:
        from src.discovery.indeed_cookies import generate_chrome_prompt
        print(generate_chrome_prompt())
        return

    # Load cookies
    from src.discovery.indeed_cookies import (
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
    from src.discovery.indeed_http import fetch_indeed_authenticated

    # Read config from source_parameters if available
    queries = None
    location = "Austin, TX"
    max_pages = 2
    delay_min = 5.0
    delay_max = 10.0
    fromage = 14
    try:
        from src.utils.source_parameters import get_param
        queries = get_param('indeed', 'search_queries', default=None)
        location = get_param('indeed', 'location', default=location)
        max_pages = get_param('indeed', 'max_pages_per_query', default=max_pages)
        delay_min = get_param('indeed', 'request_delay_min', default=delay_min)
        delay_max = get_param('indeed', 'request_delay_max', default=delay_max)
        fromage = get_param('indeed', 'fromage', default=fromage)
    except ImportError:
        pass

    print(f"Fetching Indeed jobs (location={location}, max_pages={max_pages})...")
    jobs = fetch_indeed_authenticated(
        cookies,
        queries=queries,
        location=location,
        max_pages_per_query=max_pages,
        request_delay_min=delay_min,
        request_delay_max=delay_max,
        fromage=fromage,
    )

    print(f"Found {len(jobs)} jobs")

    if not jobs:
        print("No jobs found. This might indicate cookies are expired or Indeed is blocking.")
        return

    # --dry-run: print and exit
    if args.dry_run:
        for job in jobs:
            salary = job.get('salary_text') or ''
            salary_str = f" ({salary})" if salary else ''
            print(f"  {job.get('title', '?')} @ {job.get('company_name', '?')}{salary_str}")
            print(f"    {job.get('apply_url', '?')}")
        print(f"\nTotal: {len(jobs)} jobs (dry run — nothing saved)")
        return

    # === Pipeline integration ===
    import traceback
    from src.storage.supabase_client import SupabaseClient
    from src.discovery.indeed_http import normalize_for_raw_jobs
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

        # 3. Deduplication
        deduped = deduplicate_jobs(jobs)
        print(f"After dedup: {len(deduped)} jobs")

        # 4. Hard filters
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

        # 8. Complete run
        stats = {
            'indeed_raw': len(raw_jobs),
            'indeed_deduped': len(deduped),
            'indeed_filtered': len(filtered_jobs),
            'indeed_upserted': upserted,
        }
        source_stats = {
            'indeed': {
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
        print(f"\nIndeed scrape complete!")
        print(f"  Run ID: {run_id}")
        print(f"  Raw: {len(raw_jobs)} | Deduped: {len(deduped)} | Filtered: {len(filtered_jobs)} | Upserted: {upserted}")

    except Exception as e:
        print(f"Pipeline error: {e}")
        try:
            db.log_pipeline_error(
                run_id, 'indeed', 'pipeline',
                'pipeline_error', str(e)[:500],
                traceback.format_exc()[:2000]
            )
            db.fail_pipeline_run(run_id, str(e))
        except Exception:
            pass
        sys.exit(1)


if __name__ == '__main__':
    main()

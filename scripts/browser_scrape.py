"""Standalone browser-based job scraping (BuiltIn + Wellfound).

These sources are slow (BuiltIn: HTTP pagination, Wellfound: Chrome CDP)
and block the main pipeline. Run separately on your own schedule.

Usage:
    py scripts/browser_scrape.py                     # both sources
    py scripts/browser_scrape.py --builtin-only       # just BuiltIn
    py scripts/browser_scrape.py --wellfound-only     # just Wellfound
    py scripts/browser_scrape.py --dry-run            # fetch + filter, skip DB writes
"""

import argparse
import gc
import sys
import time
import traceback
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.utils.logging_config import setup_logging, get_logger
from src.utils.source_parameters import get_param
from src.storage.supabase_client import SupabaseClient
from src.discovery import builtin
from src.processing.deduplication import deduplicate_jobs
from src.processing.filters import apply_hard_filters_with_stats

logger = get_logger(__name__)


def _fetch_builtin(companies, max_pages):
    """Fetch BuiltIn Austin jobs, filter out ATS-tracked companies."""
    logger.info(f"Fetching BuiltIn Austin jobs (max_pages={max_pages})")
    jobs = builtin.fetch_jobs(max_pages=max_pages)
    if not jobs:
        return []

    if companies:
        tracked = {c['name'].lower() for c in companies}
        before = len(jobs)
        jobs = [j for j in jobs if (j.get('company_name') or '').lower() not in tracked]
        skipped = before - len(jobs)
        if skipped:
            logger.info(f"BuiltIn: filtered {skipped}/{before} jobs from ATS-tracked companies")

    logger.info(f"BuiltIn: {len(jobs)} jobs")
    return jobs


def _fetch_wellfound(companies):
    """Fetch Wellfound jobs via CDP, filter out ATS-tracked companies."""
    from src.discovery.wellfound_graphql import fetch_wellfound_authenticated

    logger.info("Fetching Wellfound jobs (CDP)")
    try:
        jobs = fetch_wellfound_authenticated()
    except Exception as e:
        logger.error(f"Wellfound fetch failed: {e}")
        logger.error(traceback.format_exc())
        return []

    if not jobs:
        return []

    if companies:
        tracked = {c['name'].lower() for c in companies}
        before = len(jobs)
        jobs = [j for j in jobs if (j.get('company_name') or '').lower() not in tracked]
        skipped = before - len(jobs)
        if skipped:
            logger.info(f"Wellfound: filtered {skipped}/{before} jobs from ATS-tracked companies")

    logger.info(f"Wellfound: {len(jobs)} jobs")
    return jobs


def main():
    parser = argparse.ArgumentParser(description="Browser-based job scraping (BuiltIn + Wellfound)")
    parser.add_argument("--builtin-only", action="store_true", help="Only run BuiltIn")
    parser.add_argument("--wellfound-only", action="store_true", help="Only run Wellfound")
    parser.add_argument("--max-pages", type=int, default=50, help="Max pages per BuiltIn keyword")
    parser.add_argument("--dry-run", action="store_true", help="Fetch + filter only, skip DB writes")
    args = parser.parse_args()

    setup_logging()
    start = time.time()

    db = SupabaseClient()
    companies = db.get_active_companies()
    logger.info(f"Loaded {len(companies)} active companies")

    run_builtin = not args.wellfound_only
    run_wellfound = not args.builtin_only

    # Phase 1: Fetch
    all_jobs = []
    source_counts = {}

    if run_builtin:
        builtin_jobs = _fetch_builtin(companies, args.max_pages)
        source_counts['builtin'] = len(builtin_jobs)
        all_jobs.extend(builtin_jobs)

    if run_wellfound:
        wf_jobs = _fetch_wellfound(companies)
        source_counts['wellfound'] = len(wf_jobs)
        all_jobs.extend(wf_jobs)

    if not all_jobs:
        logger.info("No jobs found, exiting")
        _print_summary(source_counts, 0, 0, 0, 0, time.time() - start, args.dry_run)
        return

    logger.info(f"Total raw: {len(all_jobs)} jobs")

    # Phase 2: Dedup
    deduped = deduplicate_jobs(all_jobs)
    logger.info(f"After dedup: {len(deduped)} jobs")
    del all_jobs
    gc.collect()

    # Phase 3: Hard filters
    filter_result = apply_hard_filters_with_stats(deduped)
    filtered = filter_result['passed']
    for job in filtered:
        job['passes_title_filter'] = True
    logger.info(f"After filters: {len(filtered)} jobs")
    del deduped

    if args.dry_run:
        logger.info("DRY RUN — skipping DB writes")
        _print_summary(source_counts, sum(source_counts.values()), len(filtered), 0, 0,
                       time.time() - start, True)
        return

    # Phase 4: Create pipeline run + persist
    run_id = db.create_pipeline_run()

    try:
        # Save raw jobs
        raw_saved = db.save_raw_jobs(run_id, filtered)
        logger.info(f"Saved {raw_saved} raw jobs")

        # Batch upsert
        company_lookup = db.batch_resolve_company_ids()
        try:
            pre_dedup = db.pre_upsert_title_dedup(filtered, company_lookup)
            if pre_dedup:
                logger.info(f"Pre-upsert title dedup: {pre_dedup} duplicates")
        except Exception as e:
            logger.warning(f"Pre-upsert dedup failed (non-fatal): {e}")

        upserted = db.batch_upsert_jobs(filtered, company_lookup)
        logger.info(f"Upserted {upserted} jobs")

        # Link raw → canonical
        try:
            linked = db.link_run_raw_to_canonical(run_id)
            logger.info(f"Linked {linked} raw → canonical")
        except Exception as e:
            logger.warning(f"Link raw→canonical failed (non-fatal): {e}")

        # Title dedup
        try:
            pairs = [(j.get('title', ''), j.get('company_name', ''))
                     for j in filtered if j.get('title') and j.get('company_name')]
            if pairs:
                dedup_count = db.mark_title_duplicates(pairs)
                if dedup_count:
                    logger.info(f"Title dedup: {dedup_count} duplicates marked")
        except Exception as e:
            logger.warning(f"Title dedup failed (non-fatal): {e}")

        stats = {
            'jobs_discovered': sum(source_counts.values()),
            'jobs_after_filter': len(filtered),
            'jobs_ingested': upserted,
            'sources_succeeded': sum(1 for v in source_counts.values() if v > 0),
            'sources_failed': sum(1 for v in source_counts.values() if v == 0),
        }
        db.complete_pipeline_run(run_id, stats, source_stats={
            k: {'raw_found': v} for k, v in source_counts.items()
        })

        _print_summary(source_counts, sum(source_counts.values()), len(filtered),
                       upserted, dedup_count if 'dedup_count' in dir() else 0,
                       time.time() - start, False)

    except Exception as e:
        logger.exception(f"Pipeline failed: {e}")
        db.fail_pipeline_run(run_id, str(e)[:500])
        raise


def _print_summary(source_counts, discovered, filtered, upserted, dupes, elapsed, dry_run):
    mins, secs = divmod(int(elapsed), 60)
    print()
    print("=" * 48)
    print("  BROWSER SCRAPE SUMMARY")
    print("=" * 48)
    print(f"  Duration        {mins}m {secs}s" + (" (DRY RUN)" if dry_run else ""))
    for src, count in source_counts.items():
        print(f"  {src:<16}{count:,}")
    print("-" * 48)
    print(f"  Discovered      {discovered:,}")
    print(f"  After filter    {filtered:,}")
    if not dry_run:
        print(f"  Upserted        {upserted:,}")
        if dupes:
            print(f"  Dupes marked    {dupes:,}")
    print("=" * 48)
    print()


if __name__ == '__main__':
    main()

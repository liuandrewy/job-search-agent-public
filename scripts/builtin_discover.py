"""Standalone BuiltIn company discovery.

Fetches BuiltIn Austin jobs, extracts unique company names, probes ATS
APIs to find trackable boards, and inserts new companies into Supabase.

Run separately from the main pipeline — discovery cadence is weekly,
not daily.

Usage:
    py scripts/builtin_discover.py                    # full run
    py scripts/builtin_discover.py --dry-run          # probe but don't insert
    py scripts/builtin_discover.py --max-pages 10     # limit BuiltIn pages
    py scripts/builtin_discover.py --workers 2        # reduce probe parallelism
"""

import argparse
import sys
import time
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.utils.logging_config import setup_logging, get_logger
from src.storage.supabase_client import SupabaseClient
from src.discovery import builtin
from src.config import BUILTIN_ENABLED

logger = get_logger(__name__)


def main():
    parser = argparse.ArgumentParser(description="BuiltIn Austin company discovery")
    parser.add_argument("--max-pages", type=int, default=50, help="Max BuiltIn pages per keyword")
    parser.add_argument("--workers", type=int, default=4, help="Parallel ATS probe workers")
    parser.add_argument("--dry-run", action="store_true", help="Probe only, don't insert")
    args = parser.parse_args()

    setup_logging()
    start = time.time()

    db = SupabaseClient()
    companies = db.get_active_companies()
    logger.info(f"Loaded {len(companies)} active companies")

    # Phase 1: Fetch BuiltIn jobs
    logger.info(f"Fetching BuiltIn Austin jobs (max_pages={args.max_pages})")
    builtin_jobs = builtin.fetch_jobs(max_pages=args.max_pages)

    if not builtin_jobs:
        logger.info("No BuiltIn jobs found, exiting")
        return

    # Filter out jobs from companies already tracked via ATS
    tracked_names = {c['name'].lower() for c in companies}
    before = len(builtin_jobs)
    builtin_jobs = [
        j for j in builtin_jobs
        if (j.get('company_name') or '').lower() not in tracked_names
    ]
    skipped = before - len(builtin_jobs)
    logger.info(f"BuiltIn: {len(builtin_jobs)} jobs from untracked companies ({skipped} filtered as ATS-tracked)")

    # Phase 2: Company discovery
    if args.dry_run:
        from src.discovery.builtin import extract_unique_companies
        from src.utils.slug_generator import generate_slugs
        from src.utils.ats_prober import probe_company

        company_names = extract_unique_companies(builtin_jobs)
        existing_names = {c['name'].lower() for c in companies}
        existing_tokens = {c['ats_token'].lower() for c in companies}

        candidates = []
        for name in company_names:
            if name.lower() in existing_names:
                continue
            slugs = generate_slugs(name)
            if not slugs or any(s in existing_tokens for s in slugs):
                continue
            candidates.append(name)

        logger.info(f"DRY RUN: {len(candidates)} candidates to probe (not inserting)")
        for name in candidates[:20]:
            slugs = generate_slugs(name)
            result = probe_company(slugs)
            status = f"{result['provider']}/{result['token']} ({result['job_count']} jobs)" if result else "no match"
            logger.info(f"  {name} -> {status}")
        if len(candidates) > 20:
            logger.info(f"  ... and {len(candidates) - 20} more")
    else:
        new_count, new_companies = builtin.discover_new_companies(
            builtin_jobs, db, existing_companies=companies,
        )
        elapsed = time.time() - start
        logger.info(f"Discovery complete: {new_count} new companies in {elapsed:.0f}s")

        if new_companies:
            logger.info("New companies added:")
            for c in new_companies:
                logger.info(f"  {c.get('name', '?')} ({c.get('ats_provider', '?')}/{c.get('ats_token', '?')})")

    elapsed = time.time() - start
    logger.info(f"Total time: {elapsed:.0f}s")


if __name__ == '__main__':
    main()

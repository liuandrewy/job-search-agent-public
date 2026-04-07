#!/usr/bin/env python3
"""Manual enrichment runner for anti-bot protected job sites.

Usage:
    # Enrich specific jobs by UUID
    python scripts/enrich_antibot.py --job-ids uuid1,uuid2,uuid3

    # Auto-detect and enrich anti-bot jobs
    python scripts/enrich_antibot.py --auto --limit 20

    # Headless mode for background/CI runs
    python scripts/enrich_antibot.py --auto --headless --limit 50
"""

import argparse
import asyncio
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

from src.config import SUPABASE_URL, SUPABASE_SERVICE_KEY
from src.storage.supabase_client import SupabaseClient
from src.enrichment.stealth_enricher import enrich_antibot_batch
from src.utils.logging_config import get_logger

logger = get_logger(__name__)


def main():
    parser = argparse.ArgumentParser(
        description='Enrich anti-bot protected jobs with full descriptions'
    )
    parser.add_argument(
        '--job-ids',
        help='Comma-separated job UUIDs to enrich'
    )
    parser.add_argument(
        '--auto',
        action='store_true',
        help='Auto-detect anti-bot jobs from database'
    )
    parser.add_argument(
        '--limit',
        type=int,
        default=20,
        help='Max jobs to enrich (default: 20)'
    )
    parser.add_argument(
        '--headless',
        action='store_true',
        help='Run browser in headless mode'
    )

    args = parser.parse_args()

    # Validate arguments
    if not args.job_ids and not args.auto:
        parser.error('Specify --job-ids or --auto')

    if args.job_ids and args.auto:
        parser.error('Cannot use both --job-ids and --auto')

    # Initialize database
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        print("Error: SUPABASE_URL and SUPABASE_SERVICE_KEY must be set")
        sys.exit(1)

    db = SupabaseClient()

    # Get job IDs
    if args.job_ids:
        job_ids = [j.strip() for j in args.job_ids.split(',')]
        logger.info(f"Enriching {len(job_ids)} specified jobs")
    else:
        # Auto-detect antibot jobs
        jobs = db.get_pending_antibot_jobs(limit=args.limit)
        job_ids = [j['id'] for j in jobs]
        logger.info(f"Auto-detected {len(job_ids)} antibot jobs from database")

    if not job_ids:
        print("No jobs to enrich")
        sys.exit(0)

    # Run enrichment
    logger.info(f"Starting enrichment of {len(job_ids)} jobs (headless={args.headless})...")

    try:
        results = asyncio.run(
            enrich_antibot_batch(
                db,
                job_ids,
                batch_size=10,
                headless=args.headless
            )
        )

        # Print results
        print("\n" + "=" * 60)
        print("Enrichment Results")
        print("=" * 60)
        print(f"✓ Enriched:  {results['enriched']}")
        print(f"✗ Failed:    {results['failed']}")
        print(f"⚠ Blocked:   {results['blocked']}")
        print(f"Total:       {sum(results.values())}")
        print("=" * 60)

        if results['blocked'] > 0:
            logger.warning(
                f"CAPTCHA detected - stopping batch. Run again to continue with remaining jobs."
            )

        sys.exit(0)

    except KeyboardInterrupt:
        print("\n\nInterrupted by user")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Enrichment failed: {e}")
        print(f"Error: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()

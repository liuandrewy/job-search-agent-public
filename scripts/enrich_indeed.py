#!/usr/bin/env python3
"""Indeed job enrichment runner with session breaks.

Runs enrichment in short bursts with breaks between sessions
to avoid detection. Designed to be run as a scheduled job.

Usage:
    # Run a single enrichment cycle (default: 3 sessions)
    python scripts/enrich_indeed.py

    # Run with custom settings
    python scripts/enrich_indeed.py --sessions 5 --batch-size 3 --break-minutes 5

    # Continuous mode (runs until interrupted)
    python scripts/enrich_indeed.py --continuous
"""

import argparse
import asyncio
import random
import sys
import time
from datetime import datetime

# Add project root to path
sys.path.insert(0, str(__file__).rsplit('scripts', 1)[0].rstrip('/\\'))

from src.utils.logging_config import setup_logging, get_logger
from src.storage.supabase_client import SupabaseClient
from src.enrichment.indeed_enricher import (
    enrich_indeed_jobs,
    get_unenriched_jobs,
    save_enriched_job,
)

logger = get_logger(__name__)

# Default configuration
DEFAULT_SESSIONS = 3          # Number of browser sessions per run
DEFAULT_BATCH_SIZE = 4        # Jobs per session (keep small)
DEFAULT_BREAK_MIN = 3         # Minimum break between sessions (minutes)
DEFAULT_BREAK_MAX = 7         # Maximum break between sessions (minutes)
MAX_RUNTIME_MINUTES = 60      # Safety limit


async def run_enrichment_session(
    db: SupabaseClient,
    batch_size: int = DEFAULT_BATCH_SIZE,
    headless: bool = True,
) -> int:
    """
    Run a single enrichment session.

    Args:
        db: Database client
        batch_size: Jobs to enrich this session
        headless: Run browser headlessly

    Returns:
        Number of jobs successfully enriched
    """
    # Get jobs needing enrichment (prioritize high-fit)
    jobs = get_unenriched_jobs(db, limit=batch_size, priority='high_fit_first')

    if not jobs:
        logger.info("No jobs need enrichment")
        return 0

    logger.info(f"Starting enrichment session with {len(jobs)} jobs")

    # Run enrichment
    enriched_jobs = await enrich_indeed_jobs(
        jobs,
        batch_size=batch_size,
        headless=headless,
    )

    # Save results
    saved_count = 0
    for job in enriched_jobs:
        job_id = job.get('id')
        if job_id and save_enriched_job(db, job_id, job):
            saved_count += 1

    logger.info(f"Session complete: {saved_count} jobs enriched and saved")
    return saved_count


async def run_enrichment_cycle(
    sessions: int = DEFAULT_SESSIONS,
    batch_size: int = DEFAULT_BATCH_SIZE,
    break_min: float = DEFAULT_BREAK_MIN,
    break_max: float = DEFAULT_BREAK_MAX,
    headless: bool = True,
) -> dict:
    """
    Run multiple enrichment sessions with breaks.

    Args:
        sessions: Number of sessions to run
        batch_size: Jobs per session
        break_min: Minimum break between sessions (minutes)
        break_max: Maximum break between sessions (minutes)
        headless: Run browser headlessly

    Returns:
        Stats dict
    """
    setup_logging()
    start_time = time.time()

    stats = {
        'sessions_completed': 0,
        'jobs_enriched': 0,
        'blocked': False,
        'start_time': datetime.now().isoformat(),
    }

    db = SupabaseClient()

    for session_num in range(sessions):
        # Check runtime limit
        elapsed_min = (time.time() - start_time) / 60
        if elapsed_min > MAX_RUNTIME_MINUTES:
            logger.warning(f"Runtime limit reached ({MAX_RUNTIME_MINUTES} min)")
            break

        logger.info(f"=== Session {session_num + 1}/{sessions} ===")

        try:
            enriched = await run_enrichment_session(db, batch_size, headless)
            stats['jobs_enriched'] += enriched
            stats['sessions_completed'] += 1

            if enriched == 0:
                # No more jobs to enrich or got blocked
                logger.info("No jobs enriched - may be blocked or queue empty")
                break

        except Exception as e:
            logger.error(f"Session {session_num + 1} failed: {e}")
            if 'blocked' in str(e).lower() or 'captcha' in str(e).lower():
                stats['blocked'] = True
                break

        # Take a break between sessions (not after the last one)
        if session_num < sessions - 1:
            break_minutes = random.uniform(break_min, break_max)
            logger.info(f"Taking a {break_minutes:.1f} minute break...")
            await asyncio.sleep(break_minutes * 60)

    stats['end_time'] = datetime.now().isoformat()
    stats['runtime_minutes'] = round((time.time() - start_time) / 60, 1)

    return stats


async def run_continuous(
    batch_size: int = DEFAULT_BATCH_SIZE,
    break_min: float = DEFAULT_BREAK_MIN,
    break_max: float = DEFAULT_BREAK_MAX,
    headless: bool = True,
):
    """
    Run enrichment continuously until interrupted.

    Takes longer breaks between cycles.
    """
    setup_logging()
    logger.info("Starting continuous enrichment mode (Ctrl+C to stop)")

    cycle = 0
    total_enriched = 0

    try:
        while True:
            cycle += 1
            logger.info(f"\n{'='*50}")
            logger.info(f"CYCLE {cycle}")
            logger.info(f"{'='*50}")

            stats = await run_enrichment_cycle(
                sessions=2,  # Fewer sessions per cycle in continuous mode
                batch_size=batch_size,
                break_min=break_min,
                break_max=break_max,
                headless=headless,
            )

            total_enriched += stats['jobs_enriched']
            logger.info(f"Cycle {cycle} complete: {stats['jobs_enriched']} enriched (total: {total_enriched})")

            if stats['blocked']:
                # Long break if we got blocked
                long_break = random.uniform(15, 30)
                logger.warning(f"Got blocked - taking {long_break:.0f} minute break")
                await asyncio.sleep(long_break * 60)
            elif stats['jobs_enriched'] == 0:
                # No jobs to enrich - wait before checking again
                wait_time = random.uniform(10, 20)
                logger.info(f"Queue empty - waiting {wait_time:.0f} minutes")
                await asyncio.sleep(wait_time * 60)
            else:
                # Normal inter-cycle break (longer than inter-session)
                cycle_break = random.uniform(8, 15)
                logger.info(f"Taking {cycle_break:.0f} minute break between cycles")
                await asyncio.sleep(cycle_break * 60)

    except KeyboardInterrupt:
        logger.info(f"\nStopped by user. Total enriched: {total_enriched}")


def main():
    parser = argparse.ArgumentParser(description='Enrich Indeed jobs with full descriptions')
    parser.add_argument('--sessions', type=int, default=DEFAULT_SESSIONS,
                        help=f'Number of browser sessions (default: {DEFAULT_SESSIONS})')
    parser.add_argument('--batch-size', type=int, default=DEFAULT_BATCH_SIZE,
                        help=f'Jobs per session (default: {DEFAULT_BATCH_SIZE})')
    parser.add_argument('--break-min', type=float, default=DEFAULT_BREAK_MIN,
                        help=f'Min break between sessions in minutes (default: {DEFAULT_BREAK_MIN})')
    parser.add_argument('--break-max', type=float, default=DEFAULT_BREAK_MAX,
                        help=f'Max break between sessions in minutes (default: {DEFAULT_BREAK_MAX})')
    parser.add_argument('--continuous', action='store_true',
                        help='Run continuously until interrupted')
    parser.add_argument('--visible', action='store_true',
                        help='Show browser window (not headless)')

    args = parser.parse_args()
    headless = not args.visible

    if args.continuous:
        asyncio.run(run_continuous(
            batch_size=args.batch_size,
            break_min=args.break_min,
            break_max=args.break_max,
            headless=headless,
        ))
    else:
        stats = asyncio.run(run_enrichment_cycle(
            sessions=args.sessions,
            batch_size=args.batch_size,
            break_min=args.break_min,
            break_max=args.break_max,
            headless=headless,
        ))
        print(f"\nEnrichment complete: {stats}")


if __name__ == '__main__':
    main()

"""CLI entry point for Path B deterministic auto-apply orchestrator.

Usage:
    py scripts/auto_apply_v3.py                           # Dry-run (default)
    py scripts/auto_apply_v3.py --execute                 # Actually submit
    py scripts/auto_apply_v3.py --execute --resume        # Resume from last session
    py scripts/auto_apply_v3.py --limit 20                # Max 20 jobs
    py scripts/auto_apply_v3.py --location austin,remote  # Filter locations
    py scripts/auto_apply_v3.py --dry-submit              # Fill forms, don't submit
"""

import argparse
import asyncio
import logging
import os
import sys

# Force unbuffered stdout so print() shows up in background/piped runs
os.environ['PYTHONUNBUFFERED'] = '1'
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(line_buffering=True)

# Ensure project root is on sys.path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from dotenv import load_dotenv
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s %(levelname)-8s %(message)s',
    datefmt='%H:%M:%S',
)


def main():
    parser = argparse.ArgumentParser(
        description='Path B: Deterministic auto-apply orchestrator',
    )
    parser.add_argument(
        '--execute', action='store_true',
        help='Actually submit applications (default: dry-run)',
    )
    parser.add_argument(
        '--resume', action='store_true',
        help='Resume from last session state',
    )
    parser.add_argument(
        '--limit', type=int, default=25,
        help='Maximum number of jobs to process (default: 25)',
    )
    parser.add_argument(
        '--location', type=str, default=None,
        help='Comma-separated location buckets (e.g., austin,remote,sf_ny)',
    )
    parser.add_argument(
        '--min-coverage', type=int, default=50, dest='min_coverage',
        help='Minimum coverage score (default: 50)',
    )
    parser.add_argument(
        '--dry-run', action='store_true', default=True, dest='dry_run',
        help='Pre-filter only, no browser (default)',
    )
    parser.add_argument(
        '--dry-submit', action='store_true', dest='dry_submit',
        help='Fill forms and validate, but do not click submit',
    )
    parser.add_argument(
        '--step', action='store_true',
        help='Debug step mode: pause after prefilter and assess for user confirmation',
    )

    args = parser.parse_args()

    # --execute overrides --dry-run
    if args.execute:
        args.dry_run = False

    # --dry-submit implies not dry-run (we open browser) but not execute
    if args.dry_submit:
        args.dry_run = False
        args.execute = False

    # Parse location buckets
    if args.location:
        args.location = [b.strip() for b in args.location.split(',')]

    from src.apply.orchestrator import run
    asyncio.run(run(args))


if __name__ == '__main__':
    main()

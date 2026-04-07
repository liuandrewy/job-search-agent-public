#!/usr/bin/env python3
"""Seed the database with initial company data.

This script loads companies from data/seed_companies.json and upserts
them into the Supabase database. Safe to run multiple times.

Usage:
    python scripts/seed_database.py

Requires:
    - .env file with SUPABASE_URL and SUPABASE_SERVICE_KEY
    - Database schema already applied (run scripts/schema.sql first)
"""

import json
import sys
from pathlib import Path

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

# Apply DNS patch for ISP DNS issues
from src.utils.dns_patch import apply_dns_patch
apply_dns_patch()

from src.config import SUPABASE_URL, SUPABASE_SERVICE_KEY
from src.storage.supabase_client import SupabaseClient
from src.utils.logging_config import setup_logging, get_logger

logger = get_logger(__name__)


def load_seed_data() -> list:
    """Load company data from seed file."""
    seed_file = Path(__file__).parent.parent / 'data' / 'seed_companies.json'

    if not seed_file.exists():
        raise FileNotFoundError(f"Seed file not found: {seed_file}")

    with open(seed_file, 'r') as f:
        return json.load(f)


def seed_companies():
    """Seed companies into the database."""
    setup_logging()

    # Validate configuration
    if not SUPABASE_URL or not SUPABASE_SERVICE_KEY:
        logger.error("SUPABASE_URL and SUPABASE_SERVICE_KEY must be set in .env")
        sys.exit(1)

    # Load seed data
    logger.info("Loading seed data...")
    companies = load_seed_data()
    logger.info(f"Found {len(companies)} companies to seed")

    # Initialize client
    client = SupabaseClient()

    # Upsert companies
    success_count = 0
    error_count = 0

    for company in companies:
        try:
            client.upsert_company(company)
            success_count += 1
            logger.debug(f"Seeded: {company['name']}")
        except Exception as e:
            error_count += 1
            logger.error(f"Failed to seed {company['name']}: {e}")

    # Report results
    logger.info(f"Seeding complete: {success_count} succeeded, {error_count} failed")

    if error_count > 0:
        sys.exit(1)


if __name__ == '__main__':
    seed_companies()

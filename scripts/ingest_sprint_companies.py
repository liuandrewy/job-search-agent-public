#!/usr/bin/env python3
"""Ingest verified companies from a discovery sprint JSON file into Supabase.

Reads a sprint_new_companies_{date}.json file and upserts each verified company
into the companies table. The pipeline will discover actual jobs on the next cycle.

Usage:
    python scripts/ingest_sprint_companies.py reports/sprint_new_companies_2026-03-23.json
    python scripts/ingest_sprint_companies.py reports/sprint_new_companies_2026-03-23.json --dry-run
"""

import argparse
import json
import sys
import os

# Allow imports from project root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.storage.supabase_client import SupabaseClient


SUPPORTED_ATS = {'greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters'}


def load_sprint_file(path: str) -> dict:
    """Load and validate the sprint JSON file."""
    if not os.path.exists(path):
        print(f"ERROR: File not found: {path}")
        sys.exit(1)

    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    if 'companies' not in data:
        print("ERROR: JSON file missing 'companies' key.")
        sys.exit(1)

    return data


def get_existing_pairs(client: SupabaseClient) -> set:
    """Load all (ats_provider, ats_token) pairs from the database."""
    all_companies = []
    page_size = 1000
    offset = 0

    while True:
        result = client.client.table('companies').select(
            'ats_provider, ats_token'
        ).range(offset, offset + page_size - 1).execute()

        all_companies.extend(result.data)
        if len(result.data) < page_size:
            break
        offset += page_size

    pairs = set()
    for c in all_companies:
        if c.get('ats_provider') and c.get('ats_token'):
            pairs.add((c['ats_provider'].lower(), c['ats_token'].lower()))

    return pairs


def main():
    parser = argparse.ArgumentParser(
        description='Ingest verified sprint companies into Supabase'
    )
    parser.add_argument(
        'file',
        help='Path to sprint_new_companies_{date}.json file'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Print what would be inserted without actually inserting'
    )
    args = parser.parse_args()

    # Load sprint data
    data = load_sprint_file(args.file)
    companies = data['companies']
    sprint_id = data.get('sprint_id', 'unknown')
    print(f"Sprint: {sprint_id}")
    print(f"Companies in file: {len(companies)}")
    print()

    if not companies:
        print("No companies to process.")
        return

    # Connect to Supabase and load existing pairs
    client = SupabaseClient()
    existing_pairs = get_existing_pairs(client)
    print(f"Existing companies in DB: {len(existing_pairs)} (provider, token) pairs")
    print()

    # Process each company
    added = 0
    already_existed = 0
    skipped_unverified = 0
    skipped_unsupported = 0
    errors = 0

    for company in companies:
        name = company.get('name', 'Unknown')
        provider = company.get('ats_provider', '').lower()
        token = company.get('ats_token', '').lower()
        verified = company.get('verified', False)
        careers_url = company.get('careers_url')

        # Skip unverified companies
        if not verified:
            print(f"  SKIP (unverified): {name}")
            skipped_unverified += 1
            continue

        # Skip unsupported ATS providers
        if provider not in SUPPORTED_ATS:
            print(f"  SKIP (unsupported ATS '{provider}'): {name}")
            skipped_unsupported += 1
            continue

        # Skip if missing required fields
        if not provider or not token:
            print(f"  SKIP (missing provider/token): {name}")
            skipped_unverified += 1
            continue

        # Check against existing pairs
        if (provider, token) in existing_pairs:
            print(f"  EXISTS: {name} ({provider}/{token})")
            already_existed += 1
            continue

        # Upsert the company
        if args.dry_run:
            print(f"  WOULD ADD: {name} ({provider}/{token})")
            added += 1
        else:
            try:
                # Use the original case from the JSON for the token
                # (Workday tokens are case-sensitive URL paths)
                original_token = company.get('ats_token', '')
                result = client.upsert_company({
                    'name': name,
                    'ats_provider': provider,
                    'ats_token': original_token,
                    'careers_url': careers_url,
                    'is_active': True,
                })
                print(f"  ADDED: {name} ({provider}/{original_token})")
                added += 1
                # Add to existing_pairs to prevent duplicate inserts within same run
                existing_pairs.add((provider, token))
            except Exception as e:
                print(f"  ERROR: {name} ({provider}/{token}): {e}")
                errors += 1

    # Summary
    print()
    print("=" * 50)
    print(f"{'DRY RUN ' if args.dry_run else ''}SUMMARY")
    print("=" * 50)
    print(f"  Added:              {added}")
    print(f"  Already existed:    {already_existed}")
    print(f"  Skipped (unverified): {skipped_unverified}")
    print(f"  Skipped (unsupported ATS): {skipped_unsupported}")
    if errors:
        print(f"  Errors:             {errors}")
    print(f"  Total processed:    {len(companies)}")

    if args.dry_run:
        print()
        print("This was a dry run. No changes were made to the database.")
        print(f"Run without --dry-run to insert {added} companies.")


if __name__ == '__main__':
    main()

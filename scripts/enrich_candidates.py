#!/usr/bin/env python3
"""Enrich discovery candidates with ATS detection.

Pulls unenriched companies from the discovery_candidates table and runs
the full enrichment pipeline:

1. Extended slug probing (Greenhouse, Lever, Ashby, SmartRecruiters)
2. Google search fallback (finds ATS boards that don't match slug patterns)

Companies with ATS found are promoted to the companies table.
Companies identified as non-supported ATS (Workday, iCIMS, etc.) are
marked with their platform but not promoted.

Usage:
    python scripts/enrich_candidates.py              # enrich all unenriched
    python scripts/enrich_candidates.py --limit 50   # first 50 only
    python scripts/enrich_candidates.py --dry-run    # report only
"""

import argparse
import io
import os
import re
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

sys.path.insert(0, str(Path(__file__).parent.parent))

from dotenv import load_dotenv
load_dotenv()

from src.storage.supabase_client import SupabaseClient
from src.enrichment.company.slug_prober import detect_ats_from_slugs
from src.utils.logging_config import setup_logging, get_logger
from src.utils.token_extractor import extract_token

logger = get_logger(__name__)

# ATS domains we can ingest (have pipeline support)
SUPPORTED_ATS = {'greenhouse', 'lever', 'ashby', 'smartrecruiters'}

# ATS patterns in Google search results that we recognize but don't ingest
KNOWN_ATS_PATTERNS = {
    'myworkdayjobs.com': 'Workday',
    'icims.com': 'iCIMS',
    'ultipro.com': 'UltiPro',
    'taleo.net': 'Taleo',
    'breezy.hr': 'Breezy HR',
    'recruitee.com': 'Recruitee',
    'bamboohr.com': 'BambooHR',
    'paylocity.com': 'Paylocity',
    'paycomonline.net': 'Paycom',
    'jobvite.com': 'Jobvite',
    'applytojob.com': 'JazzHR',
}


def google_search_ats(company_name: str, roles: List[str] = None) -> Optional[Dict]:
    """Search Google for a company's ATS board.

    Searches for the company name + "careers" on supported ATS domains.
    Falls back to a broader search if no supported ATS found.

    Args:
        company_name: Company name to search
        roles: Optional list of role titles to include in search

    Returns:
        Dict with 'provider' and 'token' if a supported ATS found,
        or {'provider': 'unsupported', 'platform': 'Workday'} etc.
        None if nothing found.
    """
    try:
        import requests

        # Build search query
        role_hint = f' "{roles[0]}"' if roles else ''
        query = (
            f'"{company_name}"{role_hint} careers '
            f'site:greenhouse.io OR site:lever.co OR site:ashbyhq.com '
            f'OR site:smartrecruiters.com'
        )

        # Use Google search via a simple scrape
        headers = {
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/131.0.0.0 Safari/537.36'
            ),
        }
        params = {'q': query, 'num': 5}
        resp = requests.get(
            'https://www.google.com/search',
            params=params,
            headers=headers,
            timeout=10,
        )

        if resp.status_code != 200:
            logger.debug(f"Google search returned {resp.status_code} for {company_name}")
            return None

        html = resp.text

        # Extract URLs from search results
        urls = re.findall(r'https?://[^\s"<>]+', html)

        # Check for supported ATS URLs
        for url in urls:
            token_info = extract_token(url)
            if token_info and token_info.get('provider') in SUPPORTED_ATS:
                return token_info

        # Check for known unsupported ATS
        for url in urls:
            url_lower = url.lower()
            for domain, platform in KNOWN_ATS_PATTERNS.items():
                if domain in url_lower:
                    return {'provider': 'unsupported', 'platform': platform, 'url': url}

        # Broader search: just company + careers
        if not roles:
            return None

        query2 = f'"{company_name}" careers jobs'
        resp2 = requests.get(
            'https://www.google.com/search',
            params={'q': query2, 'num': 5},
            headers=headers,
            timeout=10,
        )
        if resp2.status_code == 200:
            urls2 = re.findall(r'https?://[^\s"<>]+', resp2.text)
            for url in urls2:
                token_info = extract_token(url)
                if token_info and token_info.get('provider') in SUPPORTED_ATS:
                    return token_info
                url_lower = url.lower()
                for domain, platform in KNOWN_ATS_PATTERNS.items():
                    if domain in url_lower:
                        return {'provider': 'unsupported', 'platform': platform, 'url': url}

        return None

    except Exception as e:
        logger.debug(f"Google search failed for {company_name}: {e}")
        return None


def enrich_candidates(limit: int = 100, dry_run: bool = False):
    """Pull unenriched candidates and run the enrichment pipeline."""
    setup_logging()
    db = SupabaseClient()

    candidates = db.get_unenriched_candidates(limit=limit)
    if not candidates:
        print("No unenriched candidates found.")
        return

    print(f"Enriching {len(candidates)} discovery candidates...")
    print(f"Pipeline: slug_prober -> google_search")
    print(f"Mode: {'DRY RUN' if dry_run else 'SAVE'}")
    print()

    promoted = 0
    marked_unsupported = 0
    not_found = 0

    for i, cand in enumerate(candidates):
        name = cand['name']
        cand_id = cand['id']
        roles = cand.get('roles_found') or []
        print(f"  [{i+1}/{len(candidates)}] {name}", end=" ... ", flush=True)

        # Method 1: Extended slug probing
        result = detect_ats_from_slugs(name)
        method = 'slug_prober'

        # Method 2: Google search fallback
        if not result:
            time.sleep(1.5)  # Rate limit Google
            result = google_search_ats(name, roles)
            method = 'google_search'

        if result:
            provider = result.get('provider', '')

            if provider in SUPPORTED_ATS:
                token = result['token']
                print(f"{provider}/{token} (via {method})")
                if not dry_run:
                    try:
                        db.promote_candidate(cand_id, provider, token, method)
                        promoted += 1
                    except Exception as e:
                        print(f"    Error promoting: {e}")
                else:
                    promoted += 1

            elif provider == 'unsupported':
                platform = result.get('platform', 'Unknown')
                print(f"{platform} (unsupported ATS)")
                if not dry_run:
                    db.update_candidate_ats(cand_id, platform)
                marked_unsupported += 1

            else:
                print(f"unknown provider: {provider}")
                not_found += 1
        else:
            print("no ATS found")
            if not dry_run:
                try:
                    db.update_candidate_ats(cand_id, 'none_found')
                except Exception as e:
                    logger.warning(f"Failed to mark {name} as none_found: {e}")

            not_found += 1

        time.sleep(0.5)

    print(f"\n{'=' * 50}")
    print(f"Promoted to companies:    {promoted}")
    print(f"Marked unsupported ATS:   {marked_unsupported}")
    print(f"No ATS found:             {not_found}")
    print(f"Total processed:          {len(candidates)}")


def main():
    parser = argparse.ArgumentParser(description='Enrich discovery candidates with ATS detection')
    parser.add_argument('--limit', type=int, default=100, help='Max candidates to process')
    parser.add_argument('--dry-run', action='store_true', help='Report only, no DB writes')
    args = parser.parse_args()

    try:
        enrich_candidates(limit=args.limit, dry_run=args.dry_run)
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(1)


if __name__ == '__main__':
    main()

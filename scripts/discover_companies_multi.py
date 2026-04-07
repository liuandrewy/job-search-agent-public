#!/usr/bin/env python3
"""Multi-source company discovery: Wellfound + Indeed.

Scrapes job listings from Wellfound and Indeed across target cities,
extracts unique companies, cross-references with the database, and
probes ATS URLs to find correct Greenhouse/Lever/Ashby slugs.

Usage:
    python scripts/discover_companies_multi.py --dry-run
    python scripts/discover_companies_multi.py --sources wellfound
    python scripts/discover_companies_multi.py --sources indeed
    python scripts/discover_companies_multi.py --cities austin sf
    python scripts/discover_companies_multi.py --save
"""

import argparse
import io
import json
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

# Fix Windows console encoding for Unicode characters in job titles
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

import requests
from dotenv import load_dotenv

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))
load_dotenv()

from src.utils.logging_config import setup_logging, get_logger
from src.utils.token_extractor import extract_token

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# City configuration
# ---------------------------------------------------------------------------
CITY_CONFIG = {
    'austin': {
        'wellfound_slug': 'austin',
        'indeed_query': 'Austin, TX',
        'label': 'Austin',
    },
    'sf': {
        'wellfound_slug': 'san-francisco',
        'indeed_query': 'San Francisco, CA',
        'label': 'San Francisco',
    },
    'ny': {
        'wellfound_slug': 'new-york',
        'indeed_query': 'New York, NY',
        'label': 'New York',
    },
    'seattle': {
        'wellfound_slug': 'seattle',
        'indeed_query': 'Seattle, WA',
        'label': 'Seattle',
    },
}

# Role slugs to search on Wellfound
WELLFOUND_ROLES = [
    'strategy-operations',
    'operations',
    'business-operations',
    'chief-of-staff',
    'product-manager',
]

# Search queries for Indeed
INDEED_QUERIES = [
    'strategy operations',
    'business operations manager',
    'chief of staff',
    'strategic initiatives',
    'bizops',
]

# ATS probe endpoints
ATS_PROBE_URLS = {
    'greenhouse': 'https://boards.greenhouse.io/{slug}',
    'lever': 'https://jobs.lever.co/{slug}',
    'ashby': 'https://jobs.ashbyhq.com/{slug}',
}

# Headers for probing
PROBE_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        'AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/131.0.0.0 Safari/537.36'
    ),
}

PROBE_TIMEOUT = 8


# ---------------------------------------------------------------------------
# Wellfound discovery
# ---------------------------------------------------------------------------
def discover_wellfound_companies(cities: List[str]) -> Dict[str, Dict]:
    """
    Scrape Wellfound search pages and extract unique companies.

    Returns:
        Dict of {company_name: {'source': 'wellfound', 'cities': set, 'jobs': list}}
    """
    from src.discovery.wellfound_graphql import fetch_wellfound_authenticated

    print("  Wellfound: connecting to Chrome via CDP...")

    # Build search paths for target cities
    paths = []
    path_city_map = {}
    for city_key in cities:
        cfg = CITY_CONFIG[city_key]
        loc_slug = cfg['wellfound_slug']
        for role in WELLFOUND_ROLES:
            path = f'/role/l/{role}/{loc_slug}'
            paths.append(path)
            path_city_map[path] = city_key

    print(f"  Wellfound: {len(paths)} search paths across {len(cities)} cities")

    jobs = fetch_wellfound_authenticated(search_paths=paths)
    print(f"  Wellfound: {len(jobs)} total jobs fetched")

    # Map location keywords to city keys for classification
    city_patterns = {
        'austin': ['austin'],
        'sf': ['san francisco', 'sf', 'bay area', 'palo alto', 'mountain view',
               'menlo park', 'sunnyvale', 'san jose', 'oakland', 'berkeley'],
        'ny': ['new york', 'nyc', 'brooklyn', 'manhattan'],
        'seattle': ['seattle', 'bellevue', 'redmond'],
    }

    companies: Dict[str, Dict] = {}
    for job in jobs:
        name = (job.get('company_name') or '').strip()
        if not name:
            continue

        # Determine city from job location
        location = (job.get('location') or '').lower()
        matched_city = None
        for city_key in cities:
            for pat in city_patterns.get(city_key, []):
                if pat in location:
                    matched_city = city_key
                    break
            if matched_city:
                break
        if not matched_city and 'remote' in location:
            matched_city = 'remote'

        if name not in companies:
            companies[name] = {
                'source': 'wellfound',
                'cities': set(),
                'jobs': [],
            }
        if matched_city and matched_city != 'remote':
            companies[name]['cities'].add(matched_city)
        companies[name]['jobs'].append({
            'title': job.get('title', ''),
            'location': job.get('location', ''),
            'apply_url': job.get('apply_url', ''),
        })

    print(f"  Wellfound: {len(companies)} unique companies found")
    return companies


def discover_wellfound_from_db(cities: List[str]) -> Dict[str, Dict]:
    """
    Extract unique companies from Wellfound jobs already in the database.

    Fallback when live Wellfound scraping is blocked (DataDome 403).

    Returns:
        Dict of {company_name: {'source': 'wellfound_db', 'cities': set, 'jobs': list}}
    """
    from supabase import create_client

    url = os.environ.get('SUPABASE_URL')
    key = os.environ.get('SUPABASE_SERVICE_KEY')
    sb = create_client(url, key)

    # Map location keywords to city keys
    city_patterns = {
        'austin': ['austin'],
        'sf': ['san francisco', 'sf', 'bay area', 'palo alto', 'mountain view',
               'menlo park', 'sunnyvale', 'san jose', 'oakland', 'berkeley'],
        'ny': ['new york', 'nyc', 'brooklyn', 'manhattan'],
        'seattle': ['seattle', 'bellevue', 'redmond'],
    }
    target_patterns = {}
    for city_key in cities:
        for pat in city_patterns.get(city_key, []):
            target_patterns[pat] = city_key

    companies: Dict[str, Dict] = {}

    # Fetch all non-hidden wellfound jobs
    page_size = 1000
    offset = 0
    total = 0
    while True:
        r = sb.table('jobs').select(
            'company_name, title, location, canonical_url'
        ).eq(
            'is_hidden', False
        ).like(
            'canonical_url', '%wellfound%'
        ).range(offset, offset + page_size - 1).execute()

        if not r.data:
            break
        total += len(r.data)

        for job in r.data:
            name = (job.get('company_name') or '').strip()
            location = (job.get('location') or '').lower()
            if not name:
                continue

            # Check if job matches any target city
            matched_city = None
            for pattern, city_key in target_patterns.items():
                if pattern in location:
                    matched_city = city_key
                    break
            # Also include remote jobs
            if not matched_city and 'remote' in location:
                matched_city = 'remote'

            if not matched_city:
                continue

            if name not in companies:
                companies[name] = {
                    'source': 'wellfound_db',
                    'cities': set(),
                    'jobs': [],
                }
            if matched_city != 'remote':
                companies[name]['cities'].add(matched_city)
            companies[name]['jobs'].append({
                'title': job.get('title', ''),
                'location': job.get('location', ''),
                'apply_url': job.get('canonical_url', ''),
            })

        if len(r.data) < page_size:
            break
        offset += page_size

    print(f"  Wellfound DB: scanned {total} jobs, found {len(companies)} unique companies in target cities")
    return companies


# ---------------------------------------------------------------------------
# Indeed discovery (via Chrome CDP — bypasses Cloudflare)
# ---------------------------------------------------------------------------
def discover_indeed_companies(cities: List[str]) -> Dict[str, Dict]:
    """
    Scrape Indeed search pages via Chrome CDP and extract unique companies.

    Uses the multi-tab approach: opens one tab per city up front (all page
    navigations during setup), then runs JS fetches within each tab with
    180s pauses between cities to stay under Indeed's rate limit.

    Returns:
        Dict of {company_name: {'source': 'indeed', 'cities': set, 'jobs': list}}
    """
    try:
        from src.discovery.indeed_cdp import IndeedCDPSession
    except ImportError:
        print("  Indeed: indeed_cdp module not available, skipping")
        return {}

    companies: Dict[str, Dict] = {}

    # Build city tuples for multi-tab API
    city_tuples = [
        (CITY_CONFIG[c]['indeed_query'], c) for c in cities
    ]

    try:
        with IndeedCDPSession() as session:
            print(f"  Indeed CDP: multi-tab scrape across {len(cities)} cities...")
            results = session.search_all_cities(
                queries=INDEED_QUERIES,
                cities=city_tuples,
                pages_per_query=2,
            )

            for city_key, jobs in results.items():
                for job in jobs:
                    name = (job.get('company') or '').strip()
                    if not name:
                        continue
                    if name not in companies:
                        companies[name] = {
                            'source': 'indeed',
                            'cities': set(),
                            'jobs': [],
                        }
                    companies[name]['cities'].add(city_key)
                    companies[name]['jobs'].append({
                        'title': job.get('title', ''),
                        'location': job.get('location', ''),
                        'apply_url': f"https://www.indeed.com/viewjob?jk={job.get('jk', '')}",
                    })

                print(f"      {city_key}: {len(jobs)} jobs, "
                      f"{sum(1 for n in companies if city_key in companies[n]['cities'])} companies")

    except RuntimeError as e:
        print(f"  Indeed CDP: {e}")
    except Exception as e:
        print(f"  Indeed CDP: unexpected error: {e}")

    print(f"  Indeed: {len(companies)} unique companies found")
    return companies


# ---------------------------------------------------------------------------
# Database cross-reference
# ---------------------------------------------------------------------------
def load_existing_companies() -> Tuple[Dict[str, Dict], Set[str]]:
    """
    Load all companies from the database.

    Returns:
        Tuple of (companies_by_key, name_set) where key = (provider, token)
    """
    from supabase import create_client

    url = os.environ.get('SUPABASE_URL')
    key = os.environ.get('SUPABASE_SERVICE_KEY')
    if not url or not key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_KEY required")

    sb = create_client(url, key)

    # Paginate to get all companies
    all_companies = []
    page_size = 1000
    offset = 0
    while True:
        r = sb.table('companies').select('*').range(offset, offset + page_size - 1).execute()
        if not r.data:
            break
        all_companies.extend(r.data)
        if len(r.data) < page_size:
            break
        offset += page_size

    by_key = {}
    names = set()
    for c in all_companies:
        key = (c.get('ats_provider'), c.get('ats_token'))
        by_key[key] = c
        name = (c.get('name') or '').strip().lower()
        if name:
            names.add(name)

    return by_key, names


def cross_reference(
    discovered: Dict[str, Dict],
    existing_names: Set[str],
) -> Tuple[Dict[str, Dict], Dict[str, Dict]]:
    """
    Split discovered companies into known vs new.

    Uses case-insensitive name matching.

    Returns:
        Tuple of (new_companies, existing_companies)
    """
    new = {}
    existing = {}

    for name, info in discovered.items():
        if name.strip().lower() in existing_names:
            existing[name] = info
        else:
            new[name] = info

    return new, existing


# ---------------------------------------------------------------------------
# ATS slug probing
# ---------------------------------------------------------------------------
def generate_slug_candidates(company_name: str) -> List[str]:
    """
    Generate ATS slug candidates from a company name.

    Examples:
        'Acme Corp' → ['acme-corp', 'acmecorp', 'acme']
        'DoorDash' → ['doordash']
        'AI Fleet' → ['ai-fleet', 'aifleet']  # generic example
    """
    name = company_name.strip()
    slugs = set()

    # Full name: lowercase, spaces/special → hyphens
    slug_full = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    if slug_full:
        slugs.add(slug_full)

    # No separators
    slug_compact = re.sub(r'[^a-z0-9]', '', name.lower())
    if slug_compact and slug_compact != slug_full:
        slugs.add(slug_compact)

    # First word only (for multi-word names)
    words = re.findall(r'[a-z0-9]+', name.lower())
    if len(words) > 1:
        slugs.add(words[0])

    # Remove common suffixes
    for suffix in ['-inc', '-co', '-corp', '-llc', '-ltd', '-ai', '-io']:
        trimmed = slug_full.rstrip(suffix) if slug_full.endswith(suffix) else None
        if trimmed and trimmed != slug_full:
            slugs.add(trimmed)

    return list(slugs)


def _board_has_jobs(html: str, provider: str) -> bool:
    """
    Check if an ATS board page actually contains job listings.

    Ashby returns 200 with an empty page for ANY slug, so we must
    verify real content exists.
    """
    if not html:
        return False

    if provider == 'ashby':
        # Real Ashby boards are 100K+, empty boards are ~6K.
        # Empty boards return 200 for ANY slug with just a shell page.
        if len(html) < 20000:
            return False
        return True

    elif provider == 'greenhouse':
        # Greenhouse 404s for invalid slugs, but check anyway
        indicators = ['opening', 'job-post', 'departments']
        return any(ind in html.lower() for ind in indicators)

    elif provider == 'lever':
        # Lever shows "Page not found" for invalid slugs
        if 'page not found' in html.lower():
            return False
        indicators = ['posting-title', 'lever-job']
        return any(ind in html.lower() for ind in indicators)

    return len(html) > 5000  # Generic fallback


def probe_ats_slug(
    company_name: str,
    session: requests.Session,
) -> Optional[Dict[str, str]]:
    """
    Probe Greenhouse, Lever, and Ashby for a company's ATS slug.

    Uses GET (not HEAD) and verifies the board actually has job listings,
    avoiding Ashby's false-positive empty boards.

    Returns:
        {'provider': str, 'token': str} or None
    """
    candidates = generate_slug_candidates(company_name)

    for slug in candidates:
        for provider, url_template in ATS_PROBE_URLS.items():
            url = url_template.format(slug=slug)
            try:
                r = session.get(url, timeout=PROBE_TIMEOUT, allow_redirects=True)

                if r.status_code == 200:
                    final_url = r.url if hasattr(r, 'url') else url
                    if '404' not in final_url and 'not-found' not in final_url:
                        # Verify the board has actual job listings
                        if _board_has_jobs(r.text, provider):
                            return {'provider': provider, 'token': slug}
            except requests.RequestException:
                pass

            time.sleep(0.3)  # Don't hammer ATS providers

    return None


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def discover(
    sources: List[str],
    cities: List[str],
    dry_run: bool = True,
    save: bool = False,
    probe_ats: bool = True,
) -> Dict:
    """Run multi-source company discovery."""
    setup_logging()

    print("=" * 70)
    print("Multi-Source Company Discovery")
    print(f"Sources: {', '.join(sources)}")
    print(f"Cities:  {', '.join(CITY_CONFIG[c]['label'] for c in cities)}")
    print(f"Mode:    {'DRY RUN' if dry_run else 'SAVE TO DB' if save else 'REPORT ONLY'}")
    print("=" * 70)

    # Phase 1: Discover companies from sources
    print("\n[Phase 1] Scraping sources for companies...")
    all_discovered: Dict[str, Dict] = {}

    if 'wellfound' in sources:
        wf_companies = discover_wellfound_companies(cities)
        if not wf_companies:
            print("  Wellfound live scrape returned 0 companies. Falling back to DB...")
            wf_companies = discover_wellfound_from_db(cities)
        for name, info in wf_companies.items():
            if name in all_discovered:
                all_discovered[name]['cities'].update(info['cities'])
                all_discovered[name]['jobs'].extend(info['jobs'])
                all_discovered[name]['source'] = 'wellfound+' + all_discovered[name]['source']
            else:
                all_discovered[name] = info

    if 'indeed' in sources:
        indeed_companies = discover_indeed_companies(cities)
        for name, info in indeed_companies.items():
            if name in all_discovered:
                all_discovered[name]['cities'].update(info['cities'])
                all_discovered[name]['jobs'].extend(info['jobs'])
                if 'indeed' not in all_discovered[name]['source']:
                    all_discovered[name]['source'] += '+indeed'
            else:
                all_discovered[name] = info

    if not all_discovered:
        print("\nNo companies found from any source.")
        return {}

    print(f"\n  Total unique companies discovered: {len(all_discovered)}")

    # Phase 2: Cross-reference with database
    print("\n[Phase 2] Cross-referencing with database...")
    existing_by_key, existing_names = load_existing_companies()
    new_companies, known_companies = cross_reference(all_discovered, existing_names)

    print(f"  Already in DB: {len(known_companies)}")
    print(f"  New companies: {len(new_companies)}")

    # Phase 3: Save ALL new companies to discovery_candidates staging table
    from src.storage.supabase_client import SupabaseClient
    from src.enrichment.company.slug_prober import detect_ats_from_slugs

    db = SupabaseClient()

    if save and not dry_run and new_companies:
        print(f"\n[Phase 3] Saving {len(new_companies)} new companies to discovery_candidates...")
        staged = 0
        for name, info in new_companies.items():
            try:
                roles = [j['title'] for j in info['jobs'][:5]]
                cities_str = ', '.join(sorted(info['cities'])) if info['cities'] else ''
                db.upsert_discovery_candidate({
                    'name': name,
                    'roles_found': roles,
                    'location': cities_str,
                    'source_round': info.get('source', 'multi_discovery'),
                })
                staged += 1
            except Exception as e:
                print(f"  Error staging {name}: {e}")

        print(f"  Staged {staged}/{len(new_companies)} companies")
    elif not save or dry_run:
        print(f"\n[Phase 3] Dry run — would stage {len(new_companies)} companies to discovery_candidates")

    # Phase 4: ATS enrichment — probe staged candidates
    ats_found = {}
    if probe_ats and new_companies:
        print(f"\n[Phase 4] Probing ATS for {len(new_companies)} new companies...")
        print("  Using extended slug prober (Greenhouse, Lever, Ashby, SmartRecruiters)")

        for i, (name, info) in enumerate(new_companies.items()):
            # Use the full enrichment pipeline's slug prober (extended slugs)
            result = detect_ats_from_slugs(name)
            if result:
                status = f"{result['provider']}/{result['token']}"
            else:
                status = "no ATS found"
            print(f"  [{i+1}/{len(new_companies)}] {name} -> {status}")

            if result:
                key = (result['provider'], result['token'])
                if key in existing_by_key:
                    db_name = existing_by_key[key].get('name', '?')
                    print(f"    ↳ Already in DB as '{db_name}'")
                else:
                    ats_found[name] = result

            time.sleep(0.3)

    # Phase 5: Save ATS matches — promote candidates to companies table
    promoted = 0
    if save and not dry_run and ats_found:
        print(f"\n[Phase 5] Promoting {len(ats_found)} companies with ATS to companies table...")

        # Get candidate IDs for promotion
        for name, ats in ats_found.items():
            try:
                # Find the candidate by name
                cands = db.client.table('discovery_candidates').select('id').eq(
                    'name', name
                ).execute()
                if cands.data:
                    db.promote_candidate(
                        cands.data[0]['id'],
                        ats['provider'],
                        ats['token'],
                        'multi_discovery_slug_prober',
                    )
                    promoted += 1
                    print(f"  Promoted: {name} ({ats['provider']}/{ats['token']})")
                else:
                    # Candidate not staged (dry run or error) — save directly
                    db.upsert_company({
                        'name': name,
                        'ats_provider': ats['provider'],
                        'ats_token': ats['token'],
                        'is_active': True,
                    })
                    promoted += 1
                    print(f"  Saved directly: {name} ({ats['provider']}/{ats['token']})")
            except Exception as e:
                print(f"  Error promoting {name}: {e}")

        print(f"\n  Promoted {promoted}/{len(ats_found)} companies")

    # Phase 6: Report
    print("\n" + "=" * 70)
    print("DISCOVERY RESULTS")
    print("=" * 70)

    print(f"\nCompanies discovered:       {len(all_discovered)}")
    print(f"Already tracked in DB:      {len(known_companies)}")
    print(f"New companies:              {len(new_companies)}")
    print(f"Staged to candidates:       {len(new_companies) if (save and not dry_run) else 0}")
    print(f"ATS slug found:             {len(ats_found)}")
    print(f"Promoted to companies:      {promoted}")

    if ats_found:
        print(f"\n{'Company':<35} {'Provider':<12} {'Slug':<25} {'Cities'}")
        print("-" * 90)
        for name, ats in sorted(ats_found.items()):
            city_list = ', '.join(sorted(new_companies[name]['cities']))
            print(f"{name:<35} {ats['provider']:<12} {ats['token']:<25} {city_list}")

    no_ats = [n for n in new_companies if n not in ats_found]
    if no_ats:
        print(f"\n--- Companies without ATS slug ({len(no_ats)}) — staged for enrichment ---")
        for name in sorted(no_ats)[:30]:
            city_list = ', '.join(sorted(new_companies[name]['cities']))
            sample = new_companies[name]['jobs'][0]['title'] if new_companies[name]['jobs'] else ''
            print(f"  {name:<35} {city_list:<20} {sample}")
        if len(no_ats) > 30:
            print(f"  ... +{len(no_ats) - 30} more (all staged in discovery_candidates)")

    # Write results to JSON for review
    results_file = Path('_discovery_results.json')
    results = {
        'new_with_ats': {n: {'ats': a, 'cities': sorted(new_companies[n]['cities'])}
                         for n, a in ats_found.items()},
        'new_without_ats': {n: {'cities': sorted(info['cities']),
                                'sample_jobs': [j['title'] for j in info['jobs'][:3]]}
                            for n, info in new_companies.items() if n not in ats_found},
        'already_tracked': sorted(known_companies.keys()),
    }
    results_file.write_text(json.dumps(results, indent=2))
    print(f"\nFull results written to {results_file}")

    return results


def main():
    parser = argparse.ArgumentParser(
        description='Multi-source company discovery (Wellfound + Indeed)'
    )
    parser.add_argument(
        '--sources', nargs='+', default=['wellfound', 'indeed'],
        choices=['wellfound', 'indeed'],
        help='Sources to scrape (default: both)',
    )
    parser.add_argument(
        '--cities', nargs='+', default=['austin', 'sf', 'ny', 'seattle'],
        choices=list(CITY_CONFIG.keys()),
        help='Cities to search (default: all 4)',
    )
    parser.add_argument(
        '--dry-run', action='store_true', default=True,
        help='Report only, do not save to DB (default)',
    )
    parser.add_argument(
        '--save', action='store_true',
        help='Save discovered companies to database',
    )
    parser.add_argument(
        '--no-probe', action='store_true',
        help='Skip ATS slug probing (just list companies)',
    )
    args = parser.parse_args()

    if args.save:
        args.dry_run = False

    try:
        discover(
            sources=args.sources,
            cities=args.cities,
            dry_run=args.dry_run,
            save=args.save,
            probe_ats=not args.no_probe,
        )
    except KeyboardInterrupt:
        print("\nDiscovery interrupted.")
        sys.exit(1)
    except Exception as e:
        logger.exception(f"Discovery failed: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""Discover Austin tech companies from BuiltIn Austin job listings.

Scrapes BuiltIn Austin job listings to find companies and their ATS providers
(Greenhouse, Lever, Ashby). Discovered companies are upserted to the database
for the existing ATS API fetchers to query.

Note: Company directory pages are Cloudflare-protected, so we extract company
info from job listings instead.

Usage:
    python -m scripts.discover_builtin_companies
    python -m scripts.discover_builtin_companies --dry-run
    python -m scripts.discover_builtin_companies --max-pages 5

Requires:
    - .env file with SUPABASE_URL and SUPABASE_SERVICE_KEY
"""

import argparse
import re
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

# Add src to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

# Apply DNS patch for ISP DNS issues
from src.utils.dns_patch import apply_dns_patch
apply_dns_patch()

from src.utils.logging_config import setup_logging, get_logger
from src.utils.token_extractor import extract_token
from src.storage.supabase_client import SupabaseClient

logger = get_logger(__name__)

# Constants
BASE_URL = 'https://www.builtinaustin.com'
JOBS_URL = f'{BASE_URL}/jobs'
USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
REQUEST_DELAY = 1.0  # seconds between requests
REQUEST_TIMEOUT = 15  # seconds
DEFAULT_MAX_PAGES = 20  # ~25 jobs per page = ~500 jobs

# Additional ATS patterns not in token_extractor (for logging only)
WORKDAY_PATTERN = re.compile(r'([a-z0-9-]+)\.wd\d+\.myworkdayjobs\.com', re.IGNORECASE)
ICIMS_PATTERN = re.compile(r'careers-([a-z0-9-]+)\.icims\.com', re.IGNORECASE)
SMARTRECRUITERS_PATTERN = re.compile(r'careers\.smartrecruiters\.com/([a-zA-Z0-9-]+)', re.IGNORECASE)


def create_session() -> requests.Session:
    """Create a requests session with appropriate headers."""
    session = requests.Session()
    session.headers.update({
        'User-Agent': USER_AGENT,
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
        'Accept-Encoding': 'gzip, deflate',
        'Connection': 'keep-alive',
    })
    return session


def fetch_jobs_list(session: requests.Session, max_pages: int) -> List[Dict]:
    """
    Fetch job listings from BuiltIn Austin.

    Args:
        session: Requests session
        max_pages: Maximum pages to fetch

    Returns:
        List of job dicts with company_name and job_url
    """
    all_jobs = []

    for page in range(1, max_pages + 1):
        logger.info(f"Fetching jobs page {page}/{max_pages}")

        try:
            url = JOBS_URL if page == 1 else f'{JOBS_URL}?page={page}'
            response = session.get(url, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()

            soup = BeautifulSoup(response.text, 'lxml')
            jobs = parse_jobs_list_page(soup)

            if not jobs:
                logger.info(f"No more jobs found at page {page}, stopping")
                break

            all_jobs.extend(jobs)
            logger.info(f"Page {page}: found {len(jobs)} jobs (total: {len(all_jobs)})")

            # Rate limiting
            if page < max_pages:
                time.sleep(REQUEST_DELAY)

        except Exception as e:
            logger.error(f"Error fetching jobs page {page}: {e}")
            break

    return all_jobs


def parse_jobs_list_page(soup: BeautifulSoup) -> List[Dict]:
    """
    Parse job entries from a jobs list page.

    Args:
        soup: Parsed HTML

    Returns:
        List of job dicts with company_name and job_url
    """
    jobs = []
    job_cards = soup.select('[data-id="job-card"]')

    for card in job_cards:
        try:
            title_elem = card.select_one('[data-id="job-card-title"]')
            company_elem = card.select_one('[data-id="company-title"]')

            if not title_elem or not company_elem:
                continue

            job_url = urljoin(BASE_URL, title_elem.get('href', ''))
            company_name = company_elem.get_text(strip=True)
            job_title = title_elem.get_text(strip=True)

            if company_name and job_url:
                jobs.append({
                    'company_name': company_name,
                    'job_url': job_url,
                    'job_title': job_title,
                })

        except Exception as e:
            logger.debug(f"Failed to parse job card: {e}")
            continue

    return jobs


def extract_ats_from_job_page(session: requests.Session, job_url: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Visit a job detail page and extract ATS info from the apply button.

    Args:
        session: Requests session
        job_url: BuiltIn job detail URL

    Returns:
        Tuple of (provider, token, ats_type) or (None, None, None)
    """
    try:
        response = session.get(job_url, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()

        soup = BeautifulSoup(response.text, 'lxml')

        # Look for apply button/link with ATS URLs
        apply_selectors = [
            'a[href*="greenhouse"]',
            'a[href*="lever.co"]',
            'a[href*="ashbyhq"]',
            'a[href*="workday"]',
            'a[href*="icims"]',
            'a[href*="smartrecruiters"]',
            'a[data-id="apply-button"]',
            'a[class*="apply"]',
            'a:contains("Apply")',
        ]

        for selector in apply_selectors:
            try:
                apply_link = soup.select_one(selector)
                if apply_link:
                    apply_url = apply_link.get('href', '')
                    if apply_url:
                        return detect_ats_from_url(apply_url)
            except Exception:
                continue

        # Also look in the page content for ATS links
        for link in soup.find_all('a', href=True):
            href = link.get('href', '')
            result = detect_ats_from_url(href)
            if result[0]:  # Found an ATS
                return result

    except Exception as e:
        logger.debug(f"Failed to fetch job page {job_url}: {e}")

    return None, None, None


def detect_ats_from_url(url: str) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """
    Detect ATS provider from a URL.

    Args:
        url: URL to check

    Returns:
        Tuple of (provider, token, ats_type) where ats_type is 'api' or 'non_api'
    """
    if not url:
        return None, None, None

    # Check for API-capable ATS
    ats_info = extract_token(url)
    if ats_info:
        return ats_info['provider'], ats_info['token'], 'api'

    # Check for non-API ATS patterns
    workday_match = WORKDAY_PATTERN.search(url)
    if workday_match:
        return 'workday', workday_match.group(1), 'non_api'

    icims_match = ICIMS_PATTERN.search(url)
    if icims_match:
        return 'icims', icims_match.group(1), 'non_api'

    smartrecruiters_match = SMARTRECRUITERS_PATTERN.search(url)
    if smartrecruiters_match:
        return 'smartrecruiters', smartrecruiters_match.group(1), 'non_api'

    return None, None, None


def discover_companies(max_pages: int = DEFAULT_MAX_PAGES, dry_run: bool = False) -> Dict:
    """
    Main discovery function - find companies from BuiltIn Austin job listings.

    Strategy:
    1. Fetch job listings from BuiltIn Austin
    2. Group jobs by company
    3. For each unique company, visit one job page to find ATS apply link
    4. Extract ATS token and save to database

    Args:
        max_pages: Maximum job list pages to scrape
        dry_run: If True, don't write to database

    Returns:
        Stats dict with discovery results
    """
    setup_logging()
    logger.info(f"Starting BuiltIn Austin company discovery (max_pages={max_pages}, dry_run={dry_run})")

    session = create_session()

    stats = {
        'total_jobs': 0,
        'unique_companies': 0,
        'companies_checked': 0,
        'ats_detected': defaultdict(int),
        'api_capable': 0,
        'non_api': 0,
        'no_ats_detected': 0,
        'new_companies': 0,
        'existing_companies': 0,
        'errors': 0,
    }

    # Phase 1: Fetch job listings
    logger.info("Phase 1: Fetching job listings")
    jobs = fetch_jobs_list(session, max_pages)
    stats['total_jobs'] = len(jobs)

    if not jobs:
        logger.warning("No jobs found")
        return stats

    # Phase 2: Group jobs by company
    logger.info("Phase 2: Grouping jobs by company")
    companies: Dict[str, List[Dict]] = defaultdict(list)
    for job in jobs:
        companies[job['company_name']].append(job)

    stats['unique_companies'] = len(companies)
    logger.info(f"Found {stats['unique_companies']} unique companies from {stats['total_jobs']} jobs")

    # Phase 3: For each company, check one job page for ATS
    logger.info("Phase 3: Detecting ATS providers")
    discovered = []
    checked_companies: Set[str] = set()

    for company_name, company_jobs in companies.items():
        if company_name in checked_companies:
            continue

        stats['companies_checked'] += 1

        if stats['companies_checked'] % 20 == 0:
            logger.info(f"Checked {stats['companies_checked']}/{stats['unique_companies']} companies")

        # Try to find ATS from one of their job pages
        provider, token, ats_type = None, None, None

        for job in company_jobs[:3]:  # Try up to 3 jobs per company
            provider, token, ats_type = extract_ats_from_job_page(session, job['job_url'])
            if provider:
                break
            time.sleep(REQUEST_DELAY / 2)

        checked_companies.add(company_name)

        if provider and token:
            stats['ats_detected'][provider] += 1
            if ats_type == 'api':
                stats['api_capable'] += 1
            else:
                stats['non_api'] += 1

            discovered.append({
                'name': company_name,
                'ats_provider': provider,
                'ats_token': token,
                'ats_type': ats_type,
            })
            logger.debug(f"Found ATS for {company_name}: {provider}/{token}")
        else:
            stats['no_ats_detected'] += 1

        time.sleep(REQUEST_DELAY / 2)

    # Phase 4: Save to database (API-capable only)
    if not dry_run:
        logger.info(f"Phase 4: Saving {stats['api_capable']} API-capable companies to database")

        db = SupabaseClient()

        # Get existing companies for comparison
        existing = db.get_active_companies()
        existing_keys = {(c['ats_provider'], c['ats_token']) for c in existing}

        for company in discovered:
            if company.get('ats_type') != 'api':
                continue  # Skip non-API ATS (Workday, etc.)

            key = (company['ats_provider'], company['ats_token'])

            try:
                company_data = {
                    'name': company['name'],
                    'ats_provider': company['ats_provider'],
                    'ats_token': company['ats_token'],
                    'source': 'builtin_discovery',
                    'is_active': True,
                }

                db.upsert_company(company_data)

                if key in existing_keys:
                    stats['existing_companies'] += 1
                else:
                    stats['new_companies'] += 1
                    logger.info(f"New company: {company['name']} ({company['ats_provider']}/{company['ats_token']})")

            except Exception as e:
                logger.error(f"Failed to save {company['name']}: {e}")
                stats['errors'] += 1
    else:
        logger.info("DRY RUN - skipping database writes")
        # Count what would be new
        for company in discovered:
            if company.get('ats_type') == 'api':
                stats['new_companies'] += 1

    return stats


def print_stats(stats: Dict) -> None:
    """Print discovery statistics."""
    print("\n" + "=" * 60)
    print("BuiltIn Austin Company Discovery Results")
    print("=" * 60)
    print(f"Total jobs scraped:           {stats['total_jobs']}")
    print(f"Unique companies found:       {stats['unique_companies']}")
    print(f"Companies checked for ATS:    {stats['companies_checked']}")
    print("-" * 60)
    print("ATS Detection by Provider:")
    for provider, count in sorted(stats['ats_detected'].items()):
        api_note = " (API)" if provider in ['greenhouse', 'lever', 'ashby'] else " (no API)"
        print(f"  {provider:20s}: {count:4d}{api_note}")
    print("-" * 60)
    print(f"API-capable (can fetch jobs): {stats['api_capable']}")
    print(f"Non-API (logged only):        {stats['non_api']}")
    print(f"No ATS detected:              {stats['no_ats_detected']}")
    print("-" * 60)
    print(f"New companies added:          {stats['new_companies']}")
    print(f"Existing companies updated:   {stats['existing_companies']}")
    print(f"Errors:                       {stats['errors']}")
    print("=" * 60)


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description='Discover Austin tech companies from BuiltIn Austin'
    )
    parser.add_argument(
        '--max-pages', type=int, default=DEFAULT_MAX_PAGES,
        help=f'Maximum job list pages to scrape (default: {DEFAULT_MAX_PAGES})'
    )
    parser.add_argument(
        '--dry-run', action='store_true',
        help='Run without saving to database'
    )
    args = parser.parse_args()

    try:
        stats = discover_companies(max_pages=args.max_pages, dry_run=args.dry_run)
        print_stats(stats)

        if stats['errors'] > 0:
            sys.exit(1)

    except KeyboardInterrupt:
        print("\nDiscovery interrupted by user")
        sys.exit(1)
    except Exception as e:
        logger.exception(f"Discovery failed: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()

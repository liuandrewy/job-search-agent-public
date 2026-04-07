"""BuiltIn Austin job discovery module.

Scrapes job listings from builtinaustin.com for Austin tech jobs.
Parses JSON-LD structured data when available, falls back to HTML parsing.
"""

import json
import re
import time
from typing import List, Dict, Optional, Tuple
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from ..utils.logging_config import get_logger
from ..utils.source_parameters import get_param
from ..utils.token_extractor import extract_token

logger = get_logger(__name__)

# Constants (read from DB with hardcoded fallbacks)
BASE_URL = get_param('builtin', 'base_url', default='https://www.builtinaustin.com')
JOBS_URL = f'{BASE_URL}/jobs'
USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
REQUEST_DELAY = get_param('builtin', 'request_delay', default=1.5)
REQUEST_TIMEOUT = get_param('builtin', 'request_timeout', default=15)
MAX_PAGES = get_param('builtin', 'max_pages', default=10)

# Keyword searches to run instead of unfiltered scraping.
# Each keyword generates /jobs/search/{keyword} and paginates fully.
DEFAULT_SEARCH_KEYWORDS = ['chief', 'strategy', 'operations', 'planning']


def fetch_jobs(max_pages: int = MAX_PAGES) -> List[Dict]:
    """
    Fetch job listings from BuiltIn Austin via keyword searches.

    Runs targeted keyword searches (chief, strategy, operations, planning)
    and paginates each fully, then deduplicates across keywords by builtin_id.
    Falls back to unfiltered scraping if no keywords are configured.

    Args:
        max_pages: Maximum pages per keyword search (default 10; set high to paginate fully)

    Returns:
        List of job dicts in standardized schema, deduplicated across keywords
    """
    keywords = get_param('builtin', 'search_keywords', default=DEFAULT_SEARCH_KEYWORDS)
    if isinstance(keywords, str):
        keywords = [k.strip() for k in keywords.split(',') if k.strip()]

    if not keywords:
        logger.info("No search keywords configured, falling back to unfiltered scrape")
        return _fetch_unfiltered(max_pages)

    all_jobs = []
    session = _create_session()

    for keyword in keywords:
        keyword_jobs = _fetch_keyword_search(session, keyword, max_pages)
        all_jobs.extend(keyword_jobs)
        if keyword != keywords[-1]:
            time.sleep(REQUEST_DELAY)

    # Deduplicate across keywords by builtin_id
    seen_ids = set()
    unique_jobs = []
    for job in all_jobs:
        bid = job.get('external_id', '')
        if bid and bid in seen_ids:
            continue
        if bid:
            seen_ids.add(bid)
        unique_jobs.append(job)

    logger.info(
        f"BuiltIn Austin discovery complete: {len(all_jobs)} raw, "
        f"{len(unique_jobs)} unique (from {len(keywords)} keywords)"
    )
    return unique_jobs


def _fetch_keyword_search(session: requests.Session, keyword: str, max_pages: int) -> List[Dict]:
    """Fetch all pages for a single keyword search."""
    jobs = []
    base_path = f'{JOBS_URL}/search/{keyword}'

    for page in range(1, max_pages + 1):
        url = base_path if page == 1 else f'{base_path}?page={page}'
        logger.info(f"BuiltIn [{keyword}] page {page}/{max_pages}")

        try:
            response = session.get(url, timeout=REQUEST_TIMEOUT)
            response.raise_for_status()
            soup = BeautifulSoup(response.text, 'html.parser')

            page_jobs = _parse_html_jobs(soup)
            if not page_jobs:
                logger.info(f"BuiltIn [{keyword}] no more jobs at page {page}, stopping")
                break

            for j in page_jobs:
                j['search_keyword'] = keyword
            jobs.extend(page_jobs)

            if page < max_pages:
                time.sleep(REQUEST_DELAY)

        except Exception as e:
            logger.error(f"BuiltIn [{keyword}] page {page} error: {e}")
            break

    logger.info(f"BuiltIn [{keyword}]: {len(jobs)} jobs across {min(page, max_pages)} pages")
    return jobs


def _fetch_unfiltered(max_pages: int) -> List[Dict]:
    """Legacy: fetch unfiltered /jobs pages."""
    all_jobs = []
    session = _create_session()

    for page in range(1, max_pages + 1):
        logger.info(f"Fetching BuiltIn Austin jobs page {page}/{max_pages}")

        try:
            jobs = _fetch_jobs_page(session, page)

            if not jobs:
                logger.info(f"No more jobs found at page {page}, stopping")
                break

            all_jobs.extend(jobs)
            logger.info(f"Page {page}: found {len(jobs)} jobs (total: {len(all_jobs)})")

            if page < max_pages:
                time.sleep(REQUEST_DELAY)

        except Exception as e:
            logger.error(f"Error fetching page {page}: {e}")
            break

    logger.info(f"BuiltIn Austin discovery complete: {len(all_jobs)} total jobs")
    return all_jobs


def _create_session() -> requests.Session:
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


def _fetch_jobs_page(session: requests.Session, page: int) -> List[Dict]:
    """
    Fetch a single page of job listings.

    Args:
        session: Requests session
        page: Page number (1-indexed)

    Returns:
        List of job dicts from this page
    """
    url = JOBS_URL if page == 1 else f'{JOBS_URL}?page={page}'

    response = session.get(url, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()

    soup = BeautifulSoup(response.text, 'html.parser')

    # Try JSON-LD first (cleaner data)
    jobs = _parse_jsonld_jobs(soup)

    # Fall back to HTML parsing if no JSON-LD
    if not jobs:
        jobs = _parse_html_jobs(soup)

    return jobs


def _parse_jsonld_jobs(soup: BeautifulSoup) -> List[Dict]:
    """
    Extract jobs from JSON-LD structured data (schema.org/JobPosting).

    Args:
        soup: Parsed HTML

    Returns:
        List of job dicts, or empty list if no JSON-LD found
    """
    jobs = []

    # Find all JSON-LD script tags
    for script in soup.find_all('script', type='application/ld+json'):
        try:
            data = json.loads(script.string)

            # Handle both single objects and arrays
            items = data if isinstance(data, list) else [data]

            for item in items:
                if item.get('@type') == 'JobPosting':
                    job = _transform_jsonld_job(item)
                    if job:
                        jobs.append(job)

        except (json.JSONDecodeError, TypeError) as e:
            logger.debug(f"Failed to parse JSON-LD: {e}")
            continue

    return jobs


def _transform_jsonld_job(data: Dict) -> Optional[Dict]:
    """
    Transform a JSON-LD JobPosting to standard schema.

    Args:
        data: JSON-LD JobPosting object

    Returns:
        Standardized job dict, or None if essential fields missing
    """
    title = data.get('title', '')
    if not title:
        return None

    # Extract company name
    hiring_org = data.get('hiringOrganization', {})
    if isinstance(hiring_org, dict):
        company_name = hiring_org.get('name', '')
    else:
        company_name = str(hiring_org) if hiring_org else ''

    # Extract location
    location = _extract_jsonld_location(data.get('jobLocation', {}))

    # Extract apply URL
    apply_url = data.get('url', '') or data.get('directApply', '')

    # Extract description
    description = data.get('description', '')
    description_snippet = _clean_html(description)[:500] if description else ''

    return {
        'source': 'builtin',
        'source_identifier': 'builtinaustin.com',
        'title': title,
        'company_name': company_name,
        'location': location,
        'apply_url': apply_url,
        'description_snippet': description_snippet,
        'description_html': description,
        'raw_payload': data,
        # Additional fields for pipeline compatibility
        'canonical_url': apply_url,
    }


def _extract_jsonld_location(location_data) -> str:
    """Extract location string from JSON-LD jobLocation field."""
    if not location_data:
        return ''

    if isinstance(location_data, str):
        return location_data

    if isinstance(location_data, dict):
        address = location_data.get('address', {})
        if isinstance(address, dict) and address:
            parts = [
                address.get('addressLocality', ''),
                address.get('addressRegion', ''),
                address.get('addressCountry', '')
            ]
            result = ', '.join(p for p in parts if p)
            if result:
                return result
        elif isinstance(address, str) and address:
            return address

        # Fall back to name field
        return location_data.get('name', '')

    if isinstance(location_data, list) and location_data:
        # Take first location
        return _extract_jsonld_location(location_data[0])

    return ''


def _parse_html_jobs(soup: BeautifulSoup) -> List[Dict]:
    """
    Extract jobs by parsing HTML structure (fallback method).

    Args:
        soup: Parsed HTML

    Returns:
        List of job dicts
    """
    jobs = []

    # BuiltIn uses data-id="job-card" for job card elements
    job_cards = soup.select('[data-id="job-card"]')

    if not job_cards:
        # Fallback to other patterns
        job_cards = soup.select('.job-card') or \
                    soup.select('article[class*="job"]') or \
                    soup.select('[class*="JobCard"]')

    for card in job_cards:
        try:
            job = _parse_html_job_card(card)
            if job:
                jobs.append(job)
        except Exception as e:
            logger.debug(f"Failed to parse job card: {e}")
            continue

    return jobs


def _parse_html_job_card(card) -> Optional[Dict]:
    """
    Parse a single job card from HTML.

    Args:
        card: BeautifulSoup element for the job card

    Returns:
        Job dict or None if parsing fails
    """
    # Extract title and link - BuiltIn uses data-id="job-card-title"
    title_elem = card.select_one('[data-id="job-card-title"]') or \
                 card.select_one('a[href*="/job/"]') or \
                 card.select_one('h2 a')

    if not title_elem:
        return None

    title = title_elem.get_text(strip=True)
    href = title_elem.get('href', '')
    apply_url = urljoin(BASE_URL, href) if href else ''

    # Extract company name - BuiltIn uses data-id="company-title"
    company_elem = card.select_one('[data-id="company-title"]') or \
                   card.select_one('a[href*="/company/"]')
    company_name = company_elem.get_text(strip=True) if company_elem else ''

    # Extract location from spans — guard against company names with commas
    location = _extract_card_location(card, company_name)

    # Extract builtin job ID from card id attribute (e.g. "job-card-8941412")
    card_id = card.get('id', '')
    external_id = card_id.replace('job-card-', '') if card_id.startswith('job-card-') else ''

    if not title:
        return None

    # Default blank location to Austin (it's builtinaustin.com)
    if not location:
        location = 'Austin, TX'

    return {
        'source': 'builtin',
        'source_identifier': 'builtinaustin.com',
        'title': title,
        'company_name': company_name,
        'location': location,
        'apply_url': apply_url,
        'external_id': external_id,
        'description_snippet': '',
        'description_html': '',
        'raw_payload': {'html_source': True},
        'canonical_url': apply_url,
    }


def _extract_card_location(card, company_name: str) -> str:
    """Extract location from a job card, avoiding company name false positives.

    The old heuristic matched any span containing a comma, which picked up
    company names like "Docker, Inc" or "Kasa Living, Inc.".  This version
    validates against known location patterns.
    """
    company_lower = company_name.lower().strip()
    skip_texts = {
        'easy apply', 'saved', 'a minute ago', 'mid level',
        'senior', 'junior', 'entry level',
    }
    # US state abbreviations for validation
    _STATE_ABBREVS = {
        'AL', 'AK', 'AZ', 'AR', 'CA', 'CO', 'CT', 'DE', 'FL', 'GA',
        'HI', 'ID', 'IL', 'IN', 'IA', 'KS', 'KY', 'LA', 'ME', 'MD',
        'MA', 'MI', 'MN', 'MS', 'MO', 'MT', 'NE', 'NV', 'NH', 'NJ',
        'NM', 'NY', 'NC', 'ND', 'OH', 'OK', 'OR', 'PA', 'RI', 'SC',
        'SD', 'TN', 'TX', 'UT', 'VT', 'VA', 'WA', 'WV', 'WI', 'WY',
        'DC',
    }

    for span in card.select('span'):
        text = span.get_text(strip=True)
        if not text or len(text) > 60:
            continue
        text_lower = text.lower()
        if text_lower in skip_texts:
            continue

        # Direct matches
        if text_lower in ('remote', 'hybrid'):
            return text

        # Comma-containing text: validate it's a real location, not a company name
        if ', ' in text:
            # Skip if it matches the company name
            if text_lower == company_lower:
                continue
            # Must contain a US state abbreviation or "USA"
            parts = [p.strip() for p in text.split(',')]
            has_state = any(
                p.rstrip('.') in _STATE_ABBREVS or p == 'USA'
                for p in parts
            )
            if has_state:
                return text

    return ''


def _clean_html(html: str) -> str:
    """Remove HTML tags and normalize whitespace."""
    if not html:
        return ''
    # Remove tags
    clean = re.sub(r'<[^>]+>', ' ', html)
    # Decode entities
    clean = clean.replace('&nbsp;', ' ').replace('&amp;', '&')
    # Normalize whitespace
    clean = re.sub(r'\s+', ' ', clean)
    return clean.strip()


def fetch_builtin_description(apply_url: str, session: Optional[requests.Session] = None) -> Optional[str]:
    """Fetch full HTML description from a BuiltIn job detail page.

    Tries JSON-LD extraction first, then falls back to CSS selectors.

    Args:
        apply_url: The job's BuiltIn URL
        session: Optional requests session (creates one if not provided)

    Returns:
        HTML description string, or None on failure
    """
    if not apply_url:
        return None

    try:
        if session is None:
            session = _create_session()

        resp = session.get(apply_url, timeout=REQUEST_TIMEOUT)
        if resp.status_code != 200:
            return None

        soup = BeautifulSoup(resp.text, 'html.parser')

        # Try JSON-LD first
        jsonld_jobs = _parse_jsonld_jobs(soup)
        if jsonld_jobs and jsonld_jobs[0].get('description_html'):
            return jsonld_jobs[0]['description_html']

        # Remove noise elements
        for tag in soup.find_all(['script', 'style', 'nav', 'header', 'footer', 'noscript']):
            tag.decompose()

        # Try common description selectors
        selectors = [
            '.job-description',
            '[class*="description"]',
            'article',
            '[role="main"]',
            'main',
        ]

        for selector in selectors:
            elem = soup.select_one(selector)
            if elem:
                html_content = str(elem)
                text = elem.get_text(separator=' ', strip=True)
                if len(text) > 200:
                    return html_content

    except Exception as e:
        logger.debug(f"Failed to fetch BuiltIn description from {apply_url}: {e}")

    return None


def enrich_builtin_descriptions(jobs: List[Dict]) -> int:
    """Fetch full descriptions for BuiltIn jobs in-place.

    Args:
        jobs: List of job dicts (mutated in place)

    Returns:
        Number of jobs successfully enriched
    """
    builtin_jobs = [j for j in jobs if j.get('source') == 'builtin' and not j.get('description_html')]
    if not builtin_jobs:
        return 0

    session = _create_session()
    enriched = 0

    for job in builtin_jobs:
        desc = fetch_builtin_description(job.get('apply_url', ''), session)
        if desc:
            job['description_html'] = desc
            job['description_snippet'] = _clean_html(desc)[:500]
            enriched += 1
        time.sleep(REQUEST_DELAY)

    if enriched:
        logger.info(f"Enriched {enriched}/{len(builtin_jobs)} BuiltIn jobs with full descriptions")
    return enriched


def extract_ats_from_apply_url(apply_url: str, session: Optional[requests.Session] = None) -> Optional[Dict]:
    """
    Follow an apply URL to detect if it redirects to a known ATS.

    Args:
        apply_url: The job's apply URL
        session: Optional requests session

    Returns:
        Dict with 'provider' and 'token' if ATS detected, else None
    """
    if not apply_url:
        return None

    # First check if URL is already an ATS URL
    ats_info = extract_token(apply_url)
    if ats_info:
        return ats_info

    # Follow redirects to find final URL
    try:
        if session is None:
            session = _create_session()

        response = session.head(apply_url, allow_redirects=True, timeout=10)
        final_url = response.url

        return extract_token(final_url)

    except Exception as e:
        logger.debug(f"Failed to follow apply URL {apply_url}: {e}")
        return None


# For parsing JSON-LD from HTML string (used in tests)
def parse_jsonld_from_html(html: str) -> List[Dict]:
    """
    Parse JSON-LD JobPosting data from an HTML string.

    Args:
        html: HTML string containing JSON-LD script tags

    Returns:
        List of job dicts
    """
    soup = BeautifulSoup(html, 'html.parser')
    return _parse_jsonld_jobs(soup)


# For parsing company info (used by discovery script)
def parse_company_from_html(html: str) -> Optional[Dict]:
    """
    Parse company info from a BuiltIn company page.

    Args:
        html: HTML string of company page

    Returns:
        Dict with company info, or None if parsing fails
    """
    soup = BeautifulSoup(html, 'html.parser')

    # Extract company name
    name_elem = soup.select_one('h1') or soup.select_one('[class*="company-name"]')
    if not name_elem:
        return None

    name = name_elem.get_text(strip=True)

    # Extract careers/jobs URL - check multiple patterns
    careers_link = soup.select_one('a[href*="careers"]') or \
                   soup.select_one('a[href*="jobs"]') or \
                   soup.select_one('a[href*="/job"]') or \
                   soup.select_one('a[href*="greenhouse"]') or \
                   soup.select_one('a[href*="lever.co"]') or \
                   soup.select_one('a[href*="ashbyhq"]')

    careers_url = ''
    if careers_link:
        href = careers_link.get('href', '')
        if href.startswith('http'):
            careers_url = href
        elif href.startswith('/'):
            careers_url = urljoin(BASE_URL, href)

    # Extract website
    website_elem = soup.select_one('a[href*="://"][rel="noopener"]') or \
                   soup.select_one('[class*="website"] a')
    website = website_elem.get('href', '') if website_elem else ''

    return {
        'name': name,
        'careers_url': careers_url,
        'website': website,
    }


def extract_unique_companies(jobs: List[Dict]) -> List[str]:
    """Extract deduplicated company names from BuiltIn job listings.

    Args:
        jobs: List of job dicts as returned by fetch_jobs()

    Returns:
        Sorted list of unique company names
    """
    names = set()
    for job in jobs:
        name = (job.get('company_name') or '').strip()
        if name:
            names.add(name)
    return sorted(names)


def discover_new_companies(jobs: List[Dict], supabase_client, existing_companies: Optional[List[Dict]] = None, timeout_check=None) -> Tuple[int, List[Dict]]:
    """Discover new trackable companies from BuiltIn job data.

    Extracts company names, generates slug variants, probes ATS APIs
    (Greenhouse, Lever, Ashby), and inserts newly discovered companies.
    Uses parallel probing (4 workers) for speed.

    Args:
        jobs: List of job dicts from BuiltIn Austin
        supabase_client: SupabaseClient instance
        existing_companies: Pre-fetched active companies list (avoids redundant DB query)
        timeout_check: Optional callable returning True if pipeline timeout reached

    Returns:
        Tuple of (count_inserted, list_of_new_company_dicts)
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from ..utils.slug_generator import generate_slugs
    from ..utils.ats_prober import probe_company

    company_names = extract_unique_companies(jobs)
    if not company_names:
        return 0, []

    # Build set of existing (provider, token) pairs and lowercase names
    existing = existing_companies if existing_companies is not None else supabase_client.get_active_companies()
    existing_keys = {(c['ats_provider'], c['ats_token']) for c in existing}
    existing_names = {c['name'].lower() for c in existing}
    existing_tokens = {c['ats_token'].lower() for c in existing}

    # Pre-filter candidates that need probing
    candidates = []
    for name in company_names:
        if name.lower() in existing_names:
            continue
        slugs = generate_slugs(name)
        if not slugs:
            continue
        if any(s in existing_tokens for s in slugs):
            continue
        candidates.append((name, slugs))

    if not candidates:
        logger.info("BuiltIn company discovery: 0 candidates to probe")
        return 0, []

    logger.info(f"BuiltIn company discovery: probing {len(candidates)} candidates (4 workers)")

    new_companies = []

    def _probe_one(name_slugs):
        name, slugs = name_slugs
        return name, probe_company(slugs)

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {executor.submit(_probe_one, c): c for c in candidates}
        for future in as_completed(futures):
            # Check timeout every iteration
            if timeout_check and timeout_check():
                logger.warning("BuiltIn company discovery: aborting due to pipeline timeout")
                executor.shutdown(wait=False, cancel_futures=True)
                break

            name, result = future.result()
            if not result:
                continue

            key = (result['provider'], result['token'])
            if key in existing_keys:
                continue

            board_name = result.get('board_name') or name
            company_data = {
                'name': board_name,
                'ats_provider': result['provider'],
                'ats_token': result['token'],
                'is_active': True,
            }

            try:
                inserted = supabase_client.upsert_company(company_data)
                new_companies.append(inserted)
                existing_keys.add(key)
                logger.info(
                    f"Discovered new company: {board_name} "
                    f"({result['provider']}/{result['token']}, {result['job_count']} jobs)"
                )
            except Exception as e:
                logger.warning(f"Failed to insert company {board_name}: {e}")

    logger.info(f"BuiltIn company discovery: {len(new_companies)} new companies added")
    return len(new_companies), new_companies


if __name__ == '__main__':
    # Test run - fetch first 2 pages and print results
    from ..utils.logging_config import setup_logging
    setup_logging()

    print("Testing BuiltIn Austin job discovery...")
    print("=" * 60)

    jobs = fetch_jobs(max_pages=2)

    print(f"\nFound {len(jobs)} jobs")
    print("\nFirst 5 jobs:")
    print("-" * 60)

    for job in jobs[:5]:
        print(f"Title: {job['title']}")
        print(f"Company: {job['company_name']}")
        print(f"Location: {job['location']}")
        print(f"URL: {job['apply_url']}")
        print(f"Snippet: {job['description_snippet'][:100]}...")
        print("-" * 60)

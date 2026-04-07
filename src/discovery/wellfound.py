"""Wellfound (formerly AngelList) job discovery module.

Wellfound is a startup-focused job board with unique listings (especially
"Founding" roles) that may not appear on standard ATS boards.

Technical approach:
- Wellfound uses Next.js + Apollo GraphQL. Job data is embedded in
  __NEXT_DATA__ script tags as Apollo state cache.
- Direct HTTP requests often receive 403 (DataDome anti-bot protection).
- We attempt a browser-like GET to the public search page, parse
  __NEXT_DATA__ if available, and gracefully skip on 403/block.
- This is a Tier 2 source: one search session per daily pipeline run.

Search URLs:
- Role search: https://wellfound.com/role/l/{role-slug}/{location-slug}
- Example: https://wellfound.com/role/l/strategy-operations/austin
"""

import json
import re
import time
import traceback
from typing import List, Dict, Optional

import requests
from bs4 import BeautifulSoup

from ..utils.logging_config import get_logger

logger = get_logger(__name__)

# Browser-like headers to avoid immediate 403
REQUEST_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        'AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/131.0.0.0 Safari/537.36'
    ),
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
    'Accept-Encoding': 'gzip, deflate, br',
    'Connection': 'keep-alive',
    'Upgrade-Insecure-Requests': '1',
    'Sec-Fetch-Dest': 'document',
    'Sec-Fetch-Mode': 'navigate',
    'Sec-Fetch-Site': 'none',
    'Sec-Fetch-User': '?1',
    'Cache-Control': 'max-age=0',
}

# Role/location search paths to query
# S&O roles + Agent PM roles across Austin, Remote, SF, and NY
SEARCH_PATHS = [
    # S&O roles — Austin
    '/role/l/strategy-operations/austin',
    '/role/l/operations/austin',
    '/role/l/business-operations/austin',
    '/role/l/chief-of-staff/austin',
    # S&O roles — Remote (US-wide)
    '/role/l/strategy-operations/united-states',
    '/role/l/chief-of-staff/united-states',
    '/role/l/business-operations/united-states',
    # S&O roles — San Francisco
    '/role/l/strategy-operations/san-francisco',
    '/role/l/operations/san-francisco',
    '/role/l/business-operations/san-francisco',
    '/role/l/chief-of-staff/san-francisco',
    # S&O roles — New York
    '/role/l/strategy-operations/new-york',
    '/role/l/operations/new-york',
    '/role/l/business-operations/new-york',
    '/role/l/chief-of-staff/new-york',
    # Agent PM roles — Austin
    '/role/l/product-manager/austin',
    # Agent PM roles — Remote (US-wide)
    '/role/l/product-manager/united-states',
    # Agent PM roles — San Francisco
    '/role/l/product-manager/san-francisco',
    # Agent PM roles — New York
    '/role/l/product-manager/new-york',
    # S&O roles — Seattle
    '/role/l/strategy-operations/seattle',
    '/role/l/operations/seattle',
    '/role/l/business-operations/seattle',
    '/role/l/chief-of-staff/seattle',
    # Agent PM roles — Seattle
    '/role/l/product-manager/seattle',
]

# Delay between requests (seconds)
REQUEST_DELAY = 3.0
REQUEST_TIMEOUT = 15


def run_wellfound_discovery(run_id: str) -> List[Dict]:
    """
    Discover jobs from Wellfound search pages.

    Public entry point called by main.py pipeline.

    Args:
        run_id: Pipeline run ID for error logging

    Returns:
        List of job dicts in standard raw_jobs schema
    """
    from ..storage.supabase_client import SupabaseClient

    logger.info("Starting Wellfound discovery")
    db = SupabaseClient()
    all_jobs = []
    seen_urls = set()

    session = requests.Session()
    session.headers.update(REQUEST_HEADERS)

    for i, path in enumerate(SEARCH_PATHS):
        if i > 0:
            time.sleep(REQUEST_DELAY)

        url = f'https://wellfound.com{path}'
        logger.info(f"Wellfound: fetching {url}")

        try:
            jobs = _fetch_search_page(session, url)
            for job in jobs:
                apply_url = job.get('apply_url', '')
                if apply_url and apply_url not in seen_urls:
                    seen_urls.add(apply_url)
                    all_jobs.append(job)

        except WellfoundBlockedError:
            logger.warning("Wellfound: blocked by anti-bot protection (403). Skipping remaining searches.")
            try:
                db.log_pipeline_error(
                    run_id, 'wellfound', url[:200],
                    'blocked', 'Received 403 from Wellfound (DataDome anti-bot)',
                    None
                )
            except Exception:
                pass
            break

        except Exception as e:
            logger.error(f"Wellfound: error fetching {url}: {e}")
            try:
                db.log_pipeline_error(
                    run_id, 'wellfound', url[:200],
                    'fetch_error', str(e)[:500],
                    traceback.format_exc()[:2000]
                )
            except Exception:
                pass

    logger.info(f"Wellfound discovery complete: {len(all_jobs)} unique jobs found")
    return all_jobs


class WellfoundBlockedError(Exception):
    """Raised when Wellfound returns 403 (anti-bot block)."""
    pass


def _fetch_search_page(session: requests.Session, url: str) -> List[Dict]:
    """
    Fetch a single Wellfound search page and extract jobs.

    Args:
        session: Requests session with browser-like headers
        url: Full search URL

    Returns:
        List of standardized job dicts

    Raises:
        WellfoundBlockedError: If 403 received (anti-bot)
    """
    response = session.get(url, timeout=REQUEST_TIMEOUT)

    if response.status_code == 403:
        raise WellfoundBlockedError(f"403 Forbidden: {url}")

    if response.status_code == 404:
        logger.warning(f"Wellfound: page not found: {url}")
        return []

    response.raise_for_status()

    # Try extracting from __NEXT_DATA__ (Apollo state)
    jobs = _extract_from_next_data(response.text)
    if jobs:
        return jobs

    # Fallback: parse HTML directly
    jobs = _extract_from_html(response.text)
    return jobs


def _extract_from_next_data(html: str) -> Optional[List[Dict]]:
    """
    Extract job listings from __NEXT_DATA__ Apollo state cache.

    Wellfound embeds Apollo GraphQL cache in __NEXT_DATA__ under
    props.pageProps.apolloState.data. Job listings appear as
    objects with keys like "StartupResult:12345" or "JobListingResult:12345".

    Args:
        html: Raw HTML string

    Returns:
        List of standardized job dicts, or None if extraction fails
    """
    try:
        soup = BeautifulSoup(html, 'html.parser')
        script = soup.find('script', {'id': '__NEXT_DATA__'})
        if not script or not script.string:
            return None

        data = json.loads(script.string)

        # Try Apollo state path (most common)
        apollo_state = _get_nested(data, ['props', 'pageProps', 'apolloState', 'data'])
        if apollo_state:
            return _parse_apollo_state(apollo_state)

        # Try direct job listings path
        job_listings = _get_nested(data, ['props', 'pageProps', 'jobListings'])
        if job_listings and isinstance(job_listings, list):
            return [_transform_job_listing(j) for j in job_listings if isinstance(j, dict)]

        # Try seoLandingPage path (role pages)
        seo_jobs = _get_nested(data, ['props', 'pageProps', 'seoLandingPage', 'jobListings'])
        if seo_jobs and isinstance(seo_jobs, list):
            return [_transform_job_listing(j) for j in seo_jobs if isinstance(j, dict)]

        logger.debug("Wellfound: __NEXT_DATA__ found but no recognized job data structure")
        return None

    except json.JSONDecodeError as e:
        logger.warning(f"Wellfound: failed to parse __NEXT_DATA__ JSON: {e}")
        return None
    except Exception as e:
        logger.warning(f"Wellfound: error extracting __NEXT_DATA__: {e}")
        return None


def _parse_apollo_state(state: dict) -> List[Dict]:
    """
    Parse Apollo GraphQL cache state to extract job listings.

    Apollo state uses a flat key-value store where keys follow the pattern
    "TypeName:id". Job-related entries may be:
    - "JobListingSearchResult:..." or "JobListing:..."
    - "StartupResult:..." (company with nested jobs)

    Args:
        state: Apollo state dict

    Returns:
        List of standardized job dicts
    """
    jobs = []
    job_entries = {}
    company_entries = {}

    for key, value in state.items():
        if not isinstance(value, dict):
            continue

        typename = value.get('__typename', '')

        if typename in ('JobListing', 'JobListingSearchResult', 'JobListingResult'):
            job_entries[key] = value
        elif typename in ('Startup', 'StartupResult', 'Company'):
            company_entries[key] = value

    # Build company lookup by id AND by Apollo cache key
    company_by_id = {}
    for key, company in company_entries.items():
        cid = company.get('id')
        if cid:
            company_by_id[str(cid)] = company
        company_by_id[key] = company

    # Build reverse index: job cache key → company dict.
    # Wellfound's Apollo state links company→jobs (via highlightedJobListings)
    # but jobs have no backref to company.
    job_key_to_company = {}
    for _key, company in company_entries.items():
        for ref in company.get('highlightedJobListings') or []:
            if isinstance(ref, dict) and ref.get('__ref'):
                job_key_to_company[ref['__ref']] = company

    for key, job_data in job_entries.items():
        try:
            # Inject company backref if the job doesn't already have one
            if not (job_data.get('startup') or job_data.get('company')):
                parent = job_key_to_company.get(key)
                if parent:
                    job_data = {**job_data, 'startup': parent}

            job = _transform_apollo_job(job_data, company_by_id, state)
            if job and job.get('title'):
                jobs.append(job)
        except Exception as e:
            logger.debug(f"Wellfound: error transforming job {key}: {e}")

    return jobs


def _transform_apollo_job(
    job_data: dict,
    company_lookup: dict,
    full_state: dict
) -> Optional[Dict]:
    """
    Transform an Apollo state job entry to standard schema.

    Args:
        job_data: Job entry from Apollo state
        company_lookup: Company entries indexed by ID and cache key
        full_state: Full Apollo state for resolving references

    Returns:
        Standardized job dict or None
    """
    title = job_data.get('title') or job_data.get('jobTitle') or ''
    if not title:
        return None

    # Resolve company reference
    company_name = ''
    company_stage = ''
    company_ref = job_data.get('startup') or job_data.get('company')
    if isinstance(company_ref, dict):
        # Could be inline or a reference
        ref_id = company_ref.get('__ref') or company_ref.get('id')
        if ref_id and str(ref_id) in company_lookup:
            company_obj = company_lookup[str(ref_id)]
            company_name = company_obj.get('name', '')
            company_stage = company_obj.get('stage', '') or company_obj.get('companySize', '')
        else:
            company_name = company_ref.get('name', '')
            company_stage = company_ref.get('stage', '') or company_ref.get('companySize', '')
    elif isinstance(company_ref, str) and company_ref in company_lookup:
        company_obj = company_lookup[company_ref]
        company_name = company_obj.get('name', '')
        company_stage = company_obj.get('stage', '') or company_obj.get('companySize', '')

    # Location
    location = job_data.get('locationNames') or job_data.get('location') or ''
    if isinstance(location, list):
        location = ', '.join(str(loc) for loc in location)
    elif isinstance(location, dict):
        location = location.get('name', '')

    remote = job_data.get('remote', False)
    if remote and location and 'remote' not in location.lower():
        location = f"{location} (Remote)" if location else "Remote"

    # Build apply URL
    slug = job_data.get('slug') or job_data.get('id') or ''
    company_slug = ''
    if isinstance(company_ref, dict):
        company_slug = company_ref.get('slug', '')
        if not company_slug:
            ref_id = company_ref.get('__ref') or company_ref.get('id')
            if ref_id and str(ref_id) in company_lookup:
                company_slug = company_lookup[str(ref_id)].get('slug', '')

    if company_slug and slug:
        apply_url = f"https://wellfound.com/company/{company_slug}/jobs/{slug}"
    elif slug:
        apply_url = f"https://wellfound.com/jobs/{slug}"
    else:
        apply_url = ''

    # Description
    description = job_data.get('description') or job_data.get('descriptionSnippet') or ''
    if isinstance(description, str):
        description_snippet = _strip_html(description)[:500]
    else:
        description_snippet = ''

    # Compensation
    salary_min = None
    salary_max = None
    salary_text = None
    compensation = job_data.get('compensation') or job_data.get('salary')
    if isinstance(compensation, str):
        salary_text = compensation
    elif isinstance(compensation, dict):
        salary_min = compensation.get('min') or compensation.get('minAmount')
        salary_max = compensation.get('max') or compensation.get('maxAmount')
        salary_text = compensation.get('formattedString') or compensation.get('text')
        if salary_min:
            salary_min = int(salary_min)
        if salary_max:
            salary_max = int(salary_max)

    # Equity
    equity = job_data.get('equity') or job_data.get('equityRange')
    equity_text = None
    if isinstance(equity, str):
        equity_text = equity
    elif isinstance(equity, dict):
        equity_text = equity.get('formattedString') or equity.get('text')

    return {
        'source': 'wellfound',
        'source_identifier': 'wellfound',
        'title': title,
        'company_name': company_name,
        'location': str(location) if location else '',
        'apply_url': apply_url,
        'description_html': description if '<' in str(description) else '',
        'description_snippet': description_snippet,
        'department': '',
        'posted_at': job_data.get('liveStartAt') or job_data.get('postedAt'),
        'salary_min': salary_min,
        'salary_max': salary_max,
        'salary_currency': 'USD' if (salary_min or salary_max) else None,
        'salary_text': salary_text,
        'is_remote': bool(remote) or 'remote' in str(location).lower(),
        'raw_payload': {
            **{k: v for k, v in job_data.items() if k != '__typename'},
            '_wellfound_equity': equity_text,
            '_wellfound_company_stage': company_stage,
        }
    }


def _transform_job_listing(job_data: dict) -> Dict:
    """
    Transform a direct job listing object (non-Apollo format).

    Args:
        job_data: Job dict from pageProps.jobListings or similar

    Returns:
        Standardized job dict
    """
    title = job_data.get('title') or job_data.get('jobTitle') or ''

    # Company info
    company = job_data.get('startup') or job_data.get('company') or {}
    if isinstance(company, dict):
        company_name = company.get('name', '')
        company_slug = company.get('slug', '')
        company_stage = company.get('companySize', '') or company.get('stage', '')
    else:
        company_name = str(company) if company else ''
        company_slug = ''
        company_stage = ''

    # Location
    location = job_data.get('locationNames') or job_data.get('location') or ''
    if isinstance(location, list):
        location = ', '.join(str(loc) for loc in location)

    remote = job_data.get('remote', False)
    if remote and 'remote' not in str(location).lower():
        location = f"{location} (Remote)" if location else "Remote"

    # URL
    slug = job_data.get('slug') or job_data.get('id') or ''
    if company_slug and slug:
        apply_url = f"https://wellfound.com/company/{company_slug}/jobs/{slug}"
    elif slug:
        apply_url = f"https://wellfound.com/jobs/{slug}"
    else:
        apply_url = ''

    # Description
    description = job_data.get('description') or job_data.get('descriptionSnippet') or ''
    description_snippet = _strip_html(str(description))[:500]

    # Compensation
    salary_min = None
    salary_max = None
    salary_text = None
    compensation = job_data.get('compensation') or job_data.get('salary')
    if isinstance(compensation, str):
        salary_text = compensation
    elif isinstance(compensation, dict):
        salary_min = compensation.get('min') or compensation.get('minAmount')
        salary_max = compensation.get('max') or compensation.get('maxAmount')
        salary_text = compensation.get('formattedString')
        if salary_min:
            salary_min = int(salary_min)
        if salary_max:
            salary_max = int(salary_max)

    # Equity
    equity = job_data.get('equity') or job_data.get('equityRange')
    equity_text = None
    if isinstance(equity, str):
        equity_text = equity
    elif isinstance(equity, dict):
        equity_text = equity.get('formattedString')

    return {
        'source': 'wellfound',
        'source_identifier': 'wellfound',
        'title': title,
        'company_name': company_name,
        'location': str(location) if location else '',
        'apply_url': apply_url,
        'description_html': '',
        'description_snippet': description_snippet,
        'department': '',
        'posted_at': job_data.get('liveStartAt') or job_data.get('postedAt'),
        'salary_min': salary_min,
        'salary_max': salary_max,
        'salary_currency': 'USD' if (salary_min or salary_max) else None,
        'salary_text': salary_text,
        'is_remote': bool(remote) or 'remote' in str(location).lower(),
        'raw_payload': {
            **{k: v for k, v in job_data.items() if k != '__typename'},
            '_wellfound_equity': equity_text,
            '_wellfound_company_stage': company_stage,
        }
    }


def _extract_from_html(html: str) -> List[Dict]:
    """
    Fallback: extract job listings from HTML structure.

    Used when __NEXT_DATA__ is not available or doesn't contain job data.

    Args:
        html: Raw HTML string

    Returns:
        List of standardized job dicts (may be empty)
    """
    try:
        soup = BeautifulSoup(html, 'html.parser')

        # Look for JSON-LD structured data
        json_ld_scripts = soup.find_all('script', {'type': 'application/ld+json'})
        for script in json_ld_scripts:
            if not script.string:
                continue
            try:
                ld_data = json.loads(script.string)
                if isinstance(ld_data, dict) and ld_data.get('@type') == 'JobPosting':
                    job = _transform_jsonld_job(ld_data)
                    if job:
                        return [job]
                elif isinstance(ld_data, list):
                    jobs = []
                    for item in ld_data:
                        if isinstance(item, dict) and item.get('@type') == 'JobPosting':
                            job = _transform_jsonld_job(item)
                            if job:
                                jobs.append(job)
                    if jobs:
                        return jobs
            except json.JSONDecodeError:
                continue

        # Look for job card elements (common patterns)
        job_cards = soup.select('[data-test="JobListing"], .job-listing, [class*="JobListing"]')
        if not job_cards:
            job_cards = soup.select('a[href*="/jobs/"]')

        jobs = []
        for card in job_cards:
            job = _parse_html_job_card(card)
            if job and job.get('title'):
                jobs.append(job)

        return jobs

    except Exception as e:
        logger.debug(f"Wellfound: HTML fallback extraction failed: {e}")
        return []


def _transform_jsonld_job(ld_data: dict) -> Optional[Dict]:
    """Transform a JSON-LD JobPosting to standard schema."""
    title = ld_data.get('title', '')
    if not title:
        return None

    company = ld_data.get('hiringOrganization', {})
    company_name = company.get('name', '') if isinstance(company, dict) else ''

    location = ''
    job_location = ld_data.get('jobLocation')
    if isinstance(job_location, dict):
        address = job_location.get('address', {})
        if isinstance(address, dict):
            parts = [address.get('addressLocality', ''), address.get('addressRegion', '')]
            location = ', '.join(p for p in parts if p)
    elif isinstance(job_location, list) and job_location:
        first = job_location[0]
        if isinstance(first, dict):
            address = first.get('address', {})
            if isinstance(address, dict):
                parts = [address.get('addressLocality', ''), address.get('addressRegion', '')]
                location = ', '.join(p for p in parts if p)

    apply_url = ld_data.get('url', '')
    description = ld_data.get('description', '')

    return {
        'source': 'wellfound',
        'source_identifier': 'wellfound',
        'title': title,
        'company_name': company_name,
        'location': location,
        'apply_url': apply_url,
        'description_html': description if '<' in description else '',
        'description_snippet': _strip_html(description)[:500],
        'department': '',
        'posted_at': ld_data.get('datePosted'),
        'salary_min': None,
        'salary_max': None,
        'salary_currency': None,
        'salary_text': None,
        'is_remote': 'remote' in location.lower() if location else False,
        'raw_payload': ld_data,
    }


def _parse_html_job_card(card) -> Optional[Dict]:
    """Parse a single HTML job card element into a job dict."""
    try:
        # Extract title from heading or link
        title_el = card.select_one('h2, h3, h4, [class*="title"], [data-test="title"]')
        title = title_el.get_text(strip=True) if title_el else ''

        # Extract company name
        company_el = card.select_one('[class*="company"], [data-test="company"]')
        company_name = company_el.get_text(strip=True) if company_el else ''

        # Extract location
        location_el = card.select_one('[class*="location"], [data-test="location"]')
        location = location_el.get_text(strip=True) if location_el else ''

        # Extract URL
        link = card.get('href') or ''
        if not link:
            link_el = card.select_one('a[href]')
            link = link_el.get('href', '') if link_el else ''
        if link and not link.startswith('http'):
            link = f"https://wellfound.com{link}"

        if not title:
            return None

        return {
            'source': 'wellfound',
            'source_identifier': 'wellfound',
            'title': title,
            'company_name': company_name,
            'location': location,
            'apply_url': link,
            'description_html': '',
            'description_snippet': '',
            'department': '',
            'posted_at': None,
            'salary_min': None,
            'salary_max': None,
            'salary_currency': None,
            'salary_text': None,
            'is_remote': 'remote' in location.lower() if location else False,
            'raw_payload': {},
        }
    except Exception:
        return None


def _get_nested(data: dict, keys: list):
    """Safely traverse nested dict keys."""
    current = data
    for key in keys:
        if isinstance(current, dict):
            current = current.get(key)
        else:
            return None
    return current


def _strip_html(html: str) -> str:
    """Remove HTML tags from string."""
    if not html:
        return ''
    clean = re.sub(r'<[^>]+>', ' ', html)
    clean = re.sub(r'\s+', ' ', clean)
    return clean.strip()

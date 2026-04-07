"""Cookie-based Indeed job scraper using plain HTTP requests.

Replaces the Playwright-based scraper (indeed.py) with a simpler approach:
authenticated requests.Session with captured browser cookies, parsed with
BeautifulSoup. Same pattern as wellfound_graphql.py.
"""

import random
import time
from typing import List, Dict, Optional
from urllib.parse import urlencode

import requests
from bs4 import BeautifulSoup

from .indeed_cookies import REQUEST_HEADERS, BLOCK_MARKERS
from .salary_parser import parse_salary_text
from ..utils.logging_config import get_logger

logger = get_logger(__name__)

# Default search queries — aligned with discovery sprint target profile
DEFAULT_QUERIES = [
    # Core S&O
    "strategy and operations",
    "chief of staff",
    "bizops",
    "strategic initiatives",
    "corporate strategy",
    "business operations manager",

    # AI / Agent PM
    "product manager AI",
    "AI operations manager",
    "automation manager",
    "agent product manager",
]

REQUEST_TIMEOUT = 30


class IndeedBlockedError(Exception):
    """Raised when Indeed returns a CAPTCHA or bot detection page."""


def build_search_url(query: str, location: str, start: int = 0, fromage: int = 14) -> str:
    """Build Indeed search URL with parameters."""
    params = {
        'q': query,
        'l': location,
        'start': start,
        'fromage': fromage,
    }
    return f"https://www.indeed.com/jobs?{urlencode(params)}"


def fetch_indeed_authenticated(
    cookies: Dict[str, str],
    queries: Optional[List[str]] = None,
    location: str = "Austin, TX",
    max_pages_per_query: int = 2,
    request_delay_min: float = 5.0,
    request_delay_max: float = 10.0,
    fromage: int = 14,
) -> List[Dict]:
    """Fetch jobs from Indeed using authenticated session cookies.

    Args:
        cookies: Dict of {cookie_name: cookie_value} for authentication.
        queries: Search queries. Defaults to DEFAULT_QUERIES.
        location: Search location.
        max_pages_per_query: Max result pages per query.
        request_delay_min: Min seconds between requests.
        request_delay_max: Max seconds between requests.
        fromage: Jobs posted within last N days.

    Returns:
        List of job dicts in the standard indeed schema.
    """
    if queries is None:
        queries = DEFAULT_QUERIES

    session = requests.Session()
    session.headers.update(REQUEST_HEADERS)
    session.cookies.update(cookies)

    all_jobs = []
    seen_keys = set()

    for qi, query in enumerate(queries):
        logger.info(f"Indeed: searching '{query}' ({qi + 1}/{len(queries)})")

        for page_num in range(max_pages_per_query):
            start = page_num * 10

            # Delay between requests (skip first request)
            if qi > 0 or page_num > 0:
                delay = random.uniform(request_delay_min, request_delay_max)
                time.sleep(delay)

            url = build_search_url(query, location, start, fromage)
            logger.info(f"Indeed: fetching page {page_num + 1} for '{query}'")

            try:
                jobs, has_next = _fetch_single_page(session, url, query)

                for job in jobs:
                    key = job.get('source_identifier')
                    if key and key not in seen_keys:
                        seen_keys.add(key)
                        all_jobs.append(job)

                if not has_next:
                    break

            except IndeedBlockedError:
                logger.warning(f"Indeed: blocked on '{query}' page {page_num + 1}, retrying after 5s...")
                time.sleep(5)
                try:
                    jobs, has_next = _fetch_single_page(session, url, query)
                    for job in jobs:
                        key = job.get('source_identifier')
                        if key and key not in seen_keys:
                            seen_keys.add(key)
                            all_jobs.append(job)
                except IndeedBlockedError:
                    logger.warning("Indeed: still blocked after retry. Cookies likely expired — aborting.")
                    return all_jobs
                except Exception as e:
                    logger.error(f"Indeed: error on retry: {e}")
                    break

            except Exception as e:
                logger.error(f"Indeed: error fetching '{query}' page {page_num + 1}: {e}")
                break

    logger.info(f"Indeed authenticated discovery: {len(all_jobs)} unique jobs found")
    return all_jobs


def _fetch_single_page(
    session: requests.Session,
    url: str,
    query: str,
) -> tuple:
    """Fetch a single Indeed search page and extract jobs.

    Args:
        session: Requests session with cookies and headers.
        url: Full search URL.
        query: Original search query (for metadata).

    Returns:
        Tuple of (jobs_list, has_next_page).

    Raises:
        IndeedBlockedError: If bot detection page is returned.
    """
    response = session.get(url, timeout=REQUEST_TIMEOUT)

    if response.status_code == 403:
        raise IndeedBlockedError(f"403 Forbidden: {url}")

    response.raise_for_status()

    text = response.text
    text_lower = text.lower()

    # Check for blocking
    for marker in BLOCK_MARKERS:
        if marker in text_lower:
            raise IndeedBlockedError(f"Bot detection: '{marker}' found in response")

    soup = BeautifulSoup(text, 'html.parser')
    jobs = _extract_jobs_from_soup(soup, query)
    has_next = soup.select_one('a[data-testid="pagination-page-next"]') is not None

    logger.info(f"Indeed: extracted {len(jobs)} jobs from {url}")
    return jobs, has_next


def _extract_jobs_from_soup(soup: BeautifulSoup, query: str) -> List[Dict]:
    """Extract job listings from parsed Indeed HTML.

    Mirrors the selectors from indeed.py's extract_jobs_from_page / extract_job_from_card.
    """
    jobs = []

    # Try multiple selectors for job cards
    cards = soup.select('div.job_seen_beacon')
    if not cards:
        cards = soup.select('[data-jk]')
    if not cards:
        cards = soup.select('div.jobsearch-ResultsList > div')

    for card in cards:
        job = _extract_job_from_card(card, query)
        if job and job.get('title') and job.get('apply_url'):
            jobs.append(job)

    return jobs


def _extract_job_from_card(card, query: str) -> Optional[Dict]:
    """Extract job data from a single BeautifulSoup job card element.

    Mirrors indeed.py:303-384 but uses BeautifulSoup instead of Playwright.
    """
    # Job key (ID)
    jk_elem = card.select_one('[data-jk]')
    job_key = jk_elem.get('data-jk') if jk_elem else card.get('data-jk')

    # Title
    title = None
    title_elem = card.select_one('h2.jobTitle span[title]')
    if title_elem:
        title = title_elem.get('title')

    if not title:
        title_elem = card.select_one('h2.jobTitle a, a.jcs-JobTitle, [data-testid="jobTitle"]')
        if title_elem:
            title = title_elem.get_text(strip=True)

    if not title:
        title_elem = card.select_one('h2 a span, h2 span')
        if title_elem:
            title = title_elem.get_text(strip=True)

    # Company name
    company_elem = card.select_one('[data-testid="company-name"], span.companyName')
    company = company_elem.get_text(strip=True) if company_elem else None

    if not company:
        company_elem = card.select_one('.companyName, .company_location span:first-child')
        company = company_elem.get_text(strip=True) if company_elem else 'Unknown'

    # Location
    location_elem = card.select_one('[data-testid="text-location"], div.companyLocation')
    location = location_elem.get_text(strip=True) if location_elem else None

    # Salary
    salary_elem = card.select_one(
        '.salary-snippet-container, .salaryOnly, '
        '[data-testid="attribute_snippet_testid"], '
        '.metadata.salary-snippet-container'
    )
    salary_text = salary_elem.get_text(strip=True) if salary_elem else None

    # Snippet/description
    snippet_elem = card.select_one('.job-snippet, .underShelfFooter ul')
    snippet = snippet_elem.get_text(strip=True) if snippet_elem else None

    # Posted date
    date_elem = card.select_one('.date, span.date')
    posted_text = date_elem.get_text(strip=True) if date_elem else None

    # Build apply URL
    apply_url = f"https://www.indeed.com/viewjob?jk={job_key}" if job_key else None

    if not title or not apply_url:
        return None

    # Parse salary
    salary_data = parse_salary_text(salary_text) if salary_text else {}

    # Detect remote
    location_lower = (location or '').lower()
    is_remote = 'remote' in location_lower or 'work from home' in location_lower

    return {
        'source': 'indeed',
        'source_identifier': job_key,
        'title': title.strip() if title else '',
        'company_name': company.strip() if company else 'Unknown',
        'location': location.strip() if location else '',
        'apply_url': apply_url,
        'description_snippet': snippet[:500] if snippet else '',
        'posted_text': posted_text,
        'is_remote': is_remote,
        'salary_min': salary_data.get('salary_min'),
        'salary_max': salary_data.get('salary_max'),
        'salary_currency': salary_data.get('salary_currency', 'USD'),
        'salary_text': salary_text.strip() if salary_text else None,
        'search_query': query,
        'raw_payload': {
            'job_key': job_key,
            'posted_text': posted_text,
        },
    }


def normalize_for_raw_jobs(jobs: List[Dict], run_id: str) -> List[Dict]:
    """Transform indeed job dicts to match the raw_jobs table schema.

    Same pattern as wellfound_graphql.py:normalize_for_raw_jobs.

    Args:
        jobs: List of job dicts from fetch_indeed_authenticated.
        run_id: Pipeline run ID.

    Returns:
        List of dicts matching raw_jobs schema.
    """
    normalized = []
    for job in jobs:
        raw_payload = job.get('raw_payload', {})
        normalized.append({
            'source': 'indeed',
            'title': job.get('title', ''),
            'apply_url': job.get('apply_url', ''),
            'description_snippet': job.get('description_snippet', ''),
            'company_token': 'indeed',
            'external_id': job.get('source_identifier', ''),
            'raw_payload': raw_payload,
            'department': '',
            'posted_at': None,
            'employment_type': '',
            'is_remote': job.get('is_remote', False),
        })
    return normalized

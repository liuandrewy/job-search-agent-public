"""Chief of Staff Network job discovery module.

Scrapes job listings from chiefofstaff.network.
Uses sitemap for URL discovery, then fetches detail pages for JSON-LD structured data.
Falls back to listing page parsing if sitemap is unavailable.
"""

import json
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Dict, List, Optional

import requests
from bs4 import BeautifulSoup

from ..utils.logging_config import get_logger

logger = get_logger(__name__)

BASE_URL = 'https://www.chiefofstaff.network'
SITEMAP_URL = f'{BASE_URL}/sitemap.xml'
JOBS_URL = f'{BASE_URL}/jobs'
LISTING_PAGE_PARAM = '4b2fa278_page'
USER_AGENT = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
REQUEST_TIMEOUT = 15
MAX_WORKERS = 3
MAX_LISTING_PAGES = 5


def fetch_jobs(max_detail_pages: int = 150) -> List[Dict]:
    """Fetch all active job listings from chiefofstaff.network.

    Strategy:
    1. Get job URLs from sitemap (preferred) or listing pages (fallback)
    2. Fetch each detail page in parallel, extracting JSON-LD + apply URL
    3. Filter out expired listings

    Args:
        max_detail_pages: Cap on detail pages to fetch (safety valve)

    Returns:
        List of job dicts in standardized pipeline schema, or [] on failure
    """
    try:
        # Step 1: Collect job URLs
        job_urls = _get_job_urls_from_sitemap()
        if not job_urls:
            logger.info("chiefofstaff: sitemap unavailable, falling back to listing pages")
            job_urls = _get_job_urls_from_listings()

        if not job_urls:
            logger.warning("chiefofstaff: no job URLs found")
            return []

        # Dedupe and cap
        job_urls = list(dict.fromkeys(job_urls))[:max_detail_pages]
        logger.info(f"chiefofstaff: fetching {len(job_urls)} detail pages")

        # Step 2: Fetch detail pages in parallel
        jobs = []
        failed = 0
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futures = {pool.submit(_fetch_job_detail, url): url for url in job_urls}
            for future in as_completed(futures):
                try:
                    job = future.result()
                    if job:
                        jobs.append(job)
                    else:
                        failed += 1
                except Exception as e:
                    failed += 1
                    logger.debug(f"chiefofstaff detail fetch error: {e}")

        # Step 3: Filter expired
        active = _filter_active_jobs(jobs)

        logger.info(
            f"chiefofstaff: {len(active)} active jobs "
            f"({len(jobs)} parsed, {failed} failed, {len(jobs) - len(active)} expired)"
        )
        return active

    except requests.Timeout:
        logger.error("chiefofstaff: timeout during scrape")
        return []
    except requests.RequestException as e:
        logger.error(f"chiefofstaff: request failed: {e}")
        return []
    except Exception as e:
        logger.exception(f"chiefofstaff: unexpected error: {e}")
        return []


# ─── URL Discovery ────────────────────────────────────────────────────────────


def _get_job_urls_from_sitemap() -> List[str]:
    """Parse sitemap.xml for /jobs/ URLs."""
    try:
        resp = requests.get(SITEMAP_URL, timeout=REQUEST_TIMEOUT, headers=_headers())
        if resp.status_code != 200:
            return []

        root = ET.fromstring(resp.content)
        # Handle namespace (sitemaps use xmlns)
        ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
        urls = []
        for loc in root.findall('.//sm:loc', ns):
            url = loc.text.strip() if loc.text else ''
            if '/jobs/' in url and url != f'{BASE_URL}/jobs/':
                urls.append(url)

        # Fallback: try without namespace
        if not urls:
            for loc in root.iter('loc'):
                url = loc.text.strip() if loc.text else ''
                if '/jobs/' in url and url != f'{BASE_URL}/jobs/':
                    urls.append(url)

        logger.info(f"chiefofstaff sitemap: {len(urls)} job URLs")
        return urls

    except ET.ParseError as e:
        logger.warning(f"chiefofstaff: failed to parse sitemap XML: {e}")
        return []
    except Exception as e:
        logger.warning(f"chiefofstaff: sitemap fetch failed: {e}")
        return []


def _get_job_urls_from_listings() -> List[str]:
    """Scrape listing pages for job detail URLs (fallback)."""
    urls = []
    session = requests.Session()
    session.headers.update(_headers())

    for page in range(1, MAX_LISTING_PAGES + 1):
        try:
            page_url = JOBS_URL if page == 1 else f'{JOBS_URL}?{LISTING_PAGE_PARAM}={page}'
            resp = session.get(page_url, timeout=REQUEST_TIMEOUT)
            if resp.status_code != 200:
                break

            soup = BeautifulSoup(resp.text, 'html.parser')
            page_urls = []
            for link in soup.find_all('a', href=True):
                href = link['href']
                if href.startswith('/jobs/') and href != '/jobs/' and href != '/jobs':
                    full_url = f'{BASE_URL}{href}'
                    if full_url not in urls and full_url not in page_urls:
                        page_urls.append(full_url)

            if not page_urls:
                break

            urls.extend(page_urls)
            logger.info(f"chiefofstaff listing page {page}: {len(page_urls)} job URLs")

        except Exception as e:
            logger.warning(f"chiefofstaff: listing page {page} failed: {e}")
            break

    return urls


# ─── Detail Page Parsing ──────────────────────────────────────────────────────


def _fetch_job_detail(url: str) -> Optional[Dict]:
    """Fetch a job detail page and extract structured data.

    Args:
        url: Full URL to the job detail page

    Returns:
        Standardized job dict, or None on failure
    """
    try:
        resp = requests.get(url, timeout=REQUEST_TIMEOUT, headers=_headers())
        if resp.status_code != 200:
            return None

        soup = BeautifulSoup(resp.text, 'html.parser')

        # Extract JSON-LD (primary data source)
        json_ld = _extract_jsonld(soup)
        if not json_ld:
            return None

        # Extract external apply URL
        apply_url = _extract_apply_url(soup)

        return transform_job(json_ld, detail_url=url, apply_url=apply_url)

    except Exception as e:
        logger.debug(f"chiefofstaff: detail page failed for {url}: {e}")
        return None


def _extract_jsonld(soup: BeautifulSoup) -> Optional[Dict]:
    """Extract JobPosting JSON-LD from a page."""
    import html as html_module

    for script in soup.find_all('script', type='application/ld+json'):
        try:
            raw = script.string or ''
            # chiefofstaff.network sometimes renders &quot; and other HTML entities
            # inside the JSON-LD block (Webflow bug). Unescape before parsing.
            raw = html_module.unescape(raw)
            data = json.loads(raw)
            items = data if isinstance(data, list) else [data]
            for item in items:
                if item.get('@type') == 'JobPosting':
                    return item
        except (json.JSONDecodeError, TypeError):
            continue
    return None


def _extract_apply_url(soup: BeautifulSoup) -> str:
    """Extract external apply/ATS URL from the detail page."""
    ats_domains = [
        'greenhouse.io', 'lever.co', 'ashbyhq.com', 'paylocity.com',
        'workday.com', 'smartrecruiters.com', 'bamboohr.com', 'jobvite.com',
        'icims.com', 'myworkdayjobs.com', 'breezy.hr', 'recruitee.com',
        'jazz.co', 'applytojob.com', 'rippling.com',
    ]

    # First pass: look for links to known ATS platforms
    for link in soup.find_all('a', href=True):
        href = link['href']
        if any(domain in href for domain in ats_domains):
            return href

    # Second pass: links with "apply" text pointing externally
    for link in soup.find_all('a', href=True):
        text = link.get_text(strip=True).lower()
        href = link['href']
        if 'apply' in text and href.startswith('http') and 'chiefofstaff.network' not in href:
            return href

    return ''


# ─── Transform ────────────────────────────────────────────────────────────────


def transform_job(json_ld: Dict, detail_url: str, apply_url: str = '') -> Optional[Dict]:
    """Transform JSON-LD JobPosting + page metadata to standardized job dict.

    Args:
        json_ld: Parsed JSON-LD JobPosting object
        detail_url: URL of the chiefofstaff.network detail page
        apply_url: External ATS apply URL (if found)

    Returns:
        Standardized job dict, or None if title is missing
    """
    title = json_ld.get('title', '')
    if not title:
        return None

    # Company
    hiring_org = json_ld.get('hiringOrganization', {})
    company_name = ''
    if isinstance(hiring_org, dict):
        company_name = hiring_org.get('name', '')

    # Location
    location = _extract_location(json_ld)

    # Remote
    is_remote = json_ld.get('jobLocationType') == 'TELECOMMUTE'

    # Salary
    salary_min = salary_max = salary_currency = salary_text = None
    base_salary = json_ld.get('baseSalary')
    if isinstance(base_salary, dict):
        value = base_salary.get('value', {})
        if isinstance(value, dict):
            salary_min = value.get('minValue')
            salary_max = value.get('maxValue')
        salary_currency = base_salary.get('currency')
        if salary_min and salary_max:
            salary_text = f'${salary_min:,} - ${salary_max:,}'

    # Employment type
    emp_raw = json_ld.get('employmentType', '')
    employment_type = emp_raw.replace('_', '-').title() if emp_raw else ''

    # Dates
    posted_at = _parse_date(json_ld.get('datePosted', ''))
    valid_through = _parse_date(json_ld.get('validThrough', ''))

    # Description (JSON-LD has a summary, not the full description)
    description = json_ld.get('description', '')

    # Canonical URL: prefer external ATS URL (enables dedup with ATS providers)
    canonical = apply_url if apply_url else detail_url

    return {
        'source': 'chiefofstaff_network',
        'source_identifier': 'chiefofstaff.network',
        'title': title,
        'company_name': company_name,
        'location': location,
        'apply_url': canonical,
        'description_html': '',
        'description_snippet': description[:500] if description else '',
        'department': '',
        'posted_at': posted_at,
        'employment_type': employment_type,
        'is_remote': is_remote,
        'salary_min': salary_min,
        'salary_max': salary_max,
        'salary_currency': salary_currency,
        'salary_text': salary_text,
        'raw_payload': json_ld,
        'external_id': '',
        # Extra metadata (not used by pipeline, but useful for debugging)
        '_detail_url': detail_url,
        '_valid_through': valid_through,
    }


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _extract_location(json_ld: Dict) -> str:
    """Extract location string from JSON-LD jobLocation."""
    job_location = json_ld.get('jobLocation')
    if not job_location:
        return ''

    if isinstance(job_location, str):
        return job_location

    if isinstance(job_location, dict):
        address = job_location.get('address', {})
        if isinstance(address, dict):
            parts = [
                address.get('addressLocality', ''),
                address.get('addressRegion', ''),
            ]
            result = ', '.join(p for p in parts if p)
            if result:
                return result
            return address.get('streetAddress', '')

    if isinstance(job_location, list) and job_location:
        return _extract_location({'jobLocation': job_location[0]})

    return ''


def _parse_date(date_str: str) -> Optional[str]:
    """Parse date from JSON-LD format (e.g. 'Feb 02, 2026') to ISO."""
    if not date_str:
        return None

    # Already ISO format
    if re.match(r'^\d{4}-\d{2}-\d{2}', date_str):
        return date_str

    # chiefofstaff.network format: "Feb 02, 2026"
    for fmt in ('%b %d, %Y', '%B %d, %Y', '%m/%d/%Y', '%m/%d/%y'):
        try:
            dt = datetime.strptime(date_str.strip(), fmt)
            return dt.strftime('%Y-%m-%dT00:00:00Z')
        except ValueError:
            continue

    return None


def _filter_active_jobs(jobs: List[Dict]) -> List[Dict]:
    """Remove jobs whose validThrough date has passed."""
    now = datetime.now(timezone.utc)
    active = []
    for job in jobs:
        valid_through = job.get('_valid_through')
        if valid_through:
            try:
                expiry = datetime.fromisoformat(valid_through.replace('Z', '+00:00'))
                if expiry < now:
                    continue
            except (ValueError, TypeError):
                pass
        active.append(job)
    return active


def _headers() -> Dict[str, str]:
    """Standard request headers."""
    return {
        'User-Agent': USER_AGENT,
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
    }

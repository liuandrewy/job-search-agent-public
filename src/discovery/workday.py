"""Workday ATS job board module.

Workday uses a different API pattern than Greenhouse/Lever/Ashby.
Each company has their own tenant URL in the format:
https://{company}.wd{N}.myworkdayjobs.com/wday/cxs/{org}/{site}/jobs

The API accepts POST requests with JSON body for pagination.
"""

import re
import time
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional

import requests

from ..utils.logging_config import get_logger
from ..utils.source_parameters import get_param

logger = get_logger(__name__)

# Default timeout for Workday requests (they can be slow)
WORKDAY_TIMEOUT = get_param('workday', 'timeout', default=15)


def fetch_jobs(tenant_url: str) -> List[Dict]:
    """
    Fetch all jobs from a Workday job board.

    Args:
        tenant_url: Full Workday tenant URL
                   (e.g., 'https://dell.wd1.myworkdayjobs.com/External')
                   or just the base part (e.g., 'dell.wd1.myworkdayjobs.com/External')

    Returns:
        List of job dicts with standardized schema
    """
    # Normalize URL
    if not tenant_url.startswith('http'):
        tenant_url = f'https://{tenant_url}'

    # Remove trailing slash
    tenant_url = tenant_url.rstrip('/')

    # Parse the URL to extract components
    # Format: https://{company}.wd{N}.myworkdayjobs.com/{site}
    match = re.match(
        r'https?://([^.]+)\.wd(\d+)\.myworkdayjobs\.com/(.+)',
        tenant_url
    )

    if not match:
        logger.warning(f"Invalid Workday URL format: {tenant_url}")
        return []

    company = match.group(1)
    wd_num = match.group(2)
    site = match.group(3)

    # Build API URL
    api_url = f'https://{company}.wd{wd_num}.myworkdayjobs.com/wday/cxs/{company}/{site}/jobs'

    all_jobs = []
    offset = 0
    limit = 20  # Workday default page size

    try:
        while True:
            # Workday uses POST with JSON body
            payload = {
                'appliedFacets': {},
                'limit': limit,
                'offset': offset,
                'searchText': ''
            }

            response = requests.post(
                api_url,
                json=payload,
                headers={
                    'Content-Type': 'application/json',
                    'Accept': 'application/json'
                },
                timeout=WORKDAY_TIMEOUT
            )

            if response.status_code == 404:
                logger.warning(f"Workday board not found: {tenant_url}")
                return []

            response.raise_for_status()
            data = response.json()

            jobs = data.get('jobPostings', [])
            if not jobs:
                break

            for job in jobs:
                transformed = transform_workday_job(job, company, site, wd_num, tenant_url)
                all_jobs.append(transformed)

            # Check if we've fetched all jobs
            total = data.get('total', 0)
            offset += len(jobs)

            if offset >= total:
                break

            # Rate limiting between pages
            time.sleep(0.2)

        logger.info(f"Workday {company}/{site}: fetched {len(all_jobs)} jobs")
        return all_jobs

    except requests.Timeout:
        logger.error(f"Timeout fetching Workday {tenant_url}")
        return all_jobs  # Return what we have so far
    except requests.RequestException as e:
        logger.error(f"Request failed for Workday {tenant_url}: {e}")
        return all_jobs
    except Exception as e:
        logger.exception(f"Unexpected error for Workday {tenant_url}")
        return all_jobs


def fetch_jobs_for_companies(companies: List[Dict]) -> List[Dict]:
    """
    Fetch jobs for all Workday companies.

    Args:
        companies: List of company dicts with ats_token (full Workday URL)

    Returns:
        Combined list of all jobs
    """
    all_jobs = []

    for company in companies:
        if company.get('ats_provider') != 'workday':
            continue

        token = company.get('ats_token')
        if not token:
            continue

        logger.info(f"Fetching Workday: {token}")
        jobs = fetch_jobs(token)
        all_jobs.extend(jobs)

        # Rate limiting between companies
        time.sleep(1)

    return all_jobs


def parse_workday_date(text: Optional[str]) -> Optional[str]:
    """Parse Workday relative date strings into ISO 8601 timestamps.

    Workday returns strings like "Posted Today", "Posted 10 Days Ago",
    "Posted 30+ Days Ago". Convert these to actual timestamps.
    """
    if not text:
        return None

    text_lower = text.lower().strip()

    # Already an ISO timestamp — pass through
    if re.match(r'\d{4}-\d{2}-\d{2}', text):
        return text

    now = datetime.now(timezone.utc)

    if 'today' in text_lower:
        return now.isoformat()

    if 'yesterday' in text_lower:
        return (now - timedelta(days=1)).isoformat()

    # "Posted 10 Days Ago", "Posted 2 Weeks Ago", "Posted 1 Month Ago"
    match = re.search(r'(\d+)\+?\s*(day|week|month)', text_lower)
    if match:
        amount = int(match.group(1))
        unit = match.group(2)
        if unit == 'day':
            delta = timedelta(days=amount)
        elif unit == 'week':
            delta = timedelta(weeks=amount)
        elif unit == 'month':
            delta = timedelta(days=amount * 30)
        else:
            return None
        return (now - delta).isoformat()

    # Unrecognized format — drop it rather than crash the DB insert
    logger.debug(f"Unrecognized Workday date format: {text}")
    return None


def transform_workday_job(job: dict, company: str, site: str, wd_num: str, tenant_url: str = '') -> Dict:
    """
    Transform Workday API response to standard schema.

    Args:
        job: Raw job from Workday API
        company: Company identifier
        site: Site/board identifier
        wd_num: Workday instance number

    Returns:
        Standardized job dict
    """
    # Build apply URL
    external_path = job.get('externalPath', '')
    apply_url = f"https://{company}.wd{wd_num}.myworkdayjobs.com/{site}{external_path}"

    # Extract location
    location_parts = []
    if job.get('locationsText'):
        location_parts.append(job['locationsText'])

    # Get posted date — Workday returns relative strings like "Posted Today"
    posted_at = parse_workday_date(job.get('postedOn'))

    return {
        'source': 'workday_api',
        'source_identifier': f'{company}/{site}',
        'company_token': tenant_url,
        'title': job.get('title', ''),
        'company_name': company.replace('-', ' ').title(),
        'location': ' | '.join(location_parts) if location_parts else '',
        'apply_url': apply_url,
        'description_html': '',  # Workday list API doesn't include descriptions
        'description_snippet': job.get('bulletFields', [''])[0] if job.get('bulletFields') else '',
        'department': '',  # Not in list response
        'posted_at': posted_at,
        'salary_min': None,
        'salary_max': None,
        'salary_currency': None,
        'salary_text': None,
        'raw_payload': job
    }


def fetch_job_description(job: Dict) -> Optional[str]:
    """
    Fetch full HTML description for a single Workday job.

    Uses the externalPath from the list response to call the detail endpoint.

    Args:
        job: Job dict from transform_workday_job (needs apply_url and raw_payload.externalPath)

    Returns:
        HTML description string, or None on failure
    """
    apply_url = job.get('apply_url', '')
    raw = job.get('raw_payload', {})
    external_path = raw.get('externalPath', '')

    if not apply_url or not external_path:
        return None

    # Parse tenant info from apply_url
    match = re.match(
        r'https?://([^.]+)\.wd(\d+)\.myworkdayjobs\.com/(.+?)/',
        apply_url
    )
    if not match:
        return None

    company = match.group(1)
    wd_num = match.group(2)
    site = match.group(3)

    detail_url = f'https://{company}.wd{wd_num}.myworkdayjobs.com/wday/cxs/{company}/{site}{external_path}'

    try:
        resp = requests.get(
            detail_url,
            headers={'Accept': 'application/json'},
            timeout=WORKDAY_TIMEOUT
        )
        if resp.status_code != 200:
            return None

        data = resp.json()
        return data.get('jobPostingInfo', {}).get('jobDescription')
    except Exception as e:
        logger.debug(f"Failed to fetch Workday detail {external_path}: {e}")
        return None


def _is_req_id_only(snippet: str) -> bool:
    """Check if a snippet is just a requisition ID placeholder, not real description text.

    Returns True for patterns like 'REQ-11935', 'R12345', 'JR-100', or any
    short single-token string (<30 chars, no spaces).
    """
    if not snippet:
        return False
    snippet = snippet.strip()
    if len(snippet) >= 30:
        return False
    # Single token with no spaces — likely a req ID, not a description
    if ' ' not in snippet:
        return True
    return False


def enrich_workday_descriptions(jobs: List[Dict]) -> int:
    """
    Fetch full descriptions for a list of Workday jobs in-place.

    Sets description_html and updates description_snippet on each job.

    Args:
        jobs: List of Workday job dicts (mutated in place)

    Returns:
        Number of jobs successfully enriched
    """
    enriched = 0
    for job in jobs:
        if job.get('source') != 'workday_api':
            continue
        if job.get('description_html'):
            continue  # Already has a description

        desc = fetch_job_description(job)
        if desc:
            job['description_html'] = desc
            # Update snippet if it was empty or just a requisition ID
            if not job.get('description_snippet') or _is_req_id_only(job.get('description_snippet', '')):
                from ..discovery.greenhouse import strip_html
                job['description_snippet'] = strip_html(desc)[:500]
            enriched += 1
            time.sleep(0.2)  # Rate limit

    if enriched:
        logger.info(f"Enriched {enriched}/{len(jobs)} Workday jobs with full descriptions")
    return enriched


def check_workday_board(tenant_url: str) -> int:
    """
    Check if a Workday board exists and return job count.

    Args:
        tenant_url: Full Workday tenant URL

    Returns:
        Number of jobs if board exists, 0 otherwise
    """
    # Normalize URL
    if not tenant_url.startswith('http'):
        tenant_url = f'https://{tenant_url}'

    tenant_url = tenant_url.rstrip('/')

    # Parse the URL
    match = re.match(
        r'https?://([^.]+)\.wd(\d+)\.myworkdayjobs\.com/(.+)',
        tenant_url
    )

    if not match:
        return 0

    company = match.group(1)
    wd_num = match.group(2)
    site = match.group(3)

    api_url = f'https://{company}.wd{wd_num}.myworkdayjobs.com/wday/cxs/{company}/{site}/jobs'

    try:
        response = requests.post(
            api_url,
            json={'appliedFacets': {}, 'limit': 1, 'offset': 0, 'searchText': ''},
            headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
            timeout=10
        )

        if response.status_code == 200:
            return response.json().get('total', 0)
    except:
        pass

    return 0


# Backwards compatibility alias
def discover_workday_jobs(tenant_url: str) -> List[Dict]:
    """Legacy alias for fetch_jobs."""
    return fetch_jobs(tenant_url)

"""Greenhouse ATS direct API module.

API Docs: https://developers.greenhouse.io/job-board.html
"""

import html as html_module
import re
import time
from typing import List, Dict, Optional

import requests

from ..utils.logging_config import get_logger

logger = get_logger(__name__)


def fetch_jobs(token: str, _retries: int = 2, _backoff: float = 3.0) -> List[Dict]:
    """
    Fetch all jobs from a Greenhouse board.

    Retries on 500 errors with exponential backoff to handle transient
    rate-limiting from the Greenhouse API under concurrent load.

    Args:
        token: Company board token (e.g., 'alertmedia')

    Returns:
        List of job dicts with standardized schema
    """
    url = f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs'
    params = {'content': 'true'}

    for attempt in range(_retries + 1):
        try:
            response = requests.get(url, params=params, timeout=10)

            if response.status_code == 404:
                logger.warning(f"Greenhouse board not found: {token}")
                return []

            if response.status_code >= 500 and attempt < _retries:
                delay = _backoff * (2 ** attempt)
                logger.warning(f"Greenhouse {token}: {response.status_code}, retrying in {delay:.0f}s (attempt {attempt + 1}/{_retries})")
                time.sleep(delay)
                continue

            response.raise_for_status()
            data = response.json()

            jobs = data.get('jobs', [])
            return [transform_greenhouse_job(job, token) for job in jobs]

        except requests.Timeout:
            if attempt < _retries:
                delay = _backoff * (2 ** attempt)
                logger.warning(f"Greenhouse {token}: timeout, retrying in {delay:.0f}s (attempt {attempt + 1}/{_retries})")
                time.sleep(delay)
                continue
            logger.error(f"Timeout fetching Greenhouse {token} (after {_retries} retries)")
            return []
        except requests.RequestException as e:
            logger.error(f"Request failed for Greenhouse {token}: {e}")
            return []
        except Exception as e:
            logger.exception(f"Unexpected error for Greenhouse {token}")
            return []

    return []


def fetch_jobs_for_companies(companies: List[Dict]) -> List[Dict]:
    """
    Fetch jobs for all Greenhouse companies.

    Args:
        companies: List of company dicts with ats_token

    Returns:
        Combined list of all jobs
    """
    all_jobs = []

    for company in companies:
        if company.get('ats_provider') != 'greenhouse':
            continue

        token = company.get('ats_token')
        if not token:
            continue

        logger.info(f"Fetching Greenhouse: {token}")
        jobs = fetch_jobs(token)
        all_jobs.extend(jobs)

        # Rate limiting
        time.sleep(0.5)

    return all_jobs


def transform_greenhouse_job(job: dict, token: str) -> Dict:
    """
    Transform Greenhouse API response to standard schema.

    Args:
        job: Raw job from Greenhouse API
        token: Company token for attribution

    Returns:
        Standardized job dict
    """
    from .salary_parser import parse_greenhouse_salary

    content = job.get('content', '')

    # Extract department from departments array
    departments = job.get('departments', [])
    department = departments[0].get('name', '') if departments else ''

    # Extract posted date
    posted_at = job.get('updated_at') or job.get('first_published_at')

    # Parse salary from metadata or content
    salary = parse_greenhouse_salary(job)

    # Derive location string and is_remote flag
    raw_location = job.get('location')
    if isinstance(raw_location, dict):
        location = raw_location.get('name', '') or ''
    elif raw_location:
        location = str(raw_location)
    else:
        location = ''
    location_lower = location.lower()
    is_remote = any(kw in location_lower for kw in ['remote', 'anywhere', 'distributed'])

    return {
        'source': 'greenhouse_api',
        'source_identifier': token,
        'company_token': token,
        'title': job.get('title', ''),
        'company_name': token.replace('-', ' ').title(),
        'location': location,
        'apply_url': job.get('absolute_url', ''),
        'description_html': content,
        'description_snippet': strip_html(content)[:500],
        'department': department,
        'posted_at': posted_at,
        'employment_type': 'Full-time',
        'is_remote': is_remote,
        'salary_min': salary.get('salary_min'),
        'salary_max': salary.get('salary_max'),
        'salary_currency': salary.get('salary_currency'),
        'salary_text': salary.get('salary_text'),
        'raw_payload': job
    }


def strip_html(html: str) -> str:
    """Remove HTML tags and decode entities from string."""
    if not html:
        return ''
    # Simple regex to strip tags
    clean = re.sub(r'<[^>]+>', ' ', html)
    # Decode HTML entities (&amp; &nbsp; &lt; etc.)
    clean = html_module.unescape(clean)
    # Normalize whitespace
    clean = re.sub(r'\s+', ' ', clean)
    return clean.strip()


def get_greenhouse_api_url(company_token: str) -> str:
    """
    Build the Greenhouse API URL for a company.

    Args:
        company_token: Company's Greenhouse board token

    Returns:
        Full API URL string
    """
    return f"https://boards-api.greenhouse.io/v1/boards/{company_token}/jobs"


def enrich_greenhouse_descriptions(jobs: List[Dict]) -> int:
    """Fetch full descriptions for Greenhouse jobs in-place via per-job API.

    For each job, extracts the company token and job ID from the URL,
    then fetches the individual job endpoint to get description HTML.

    Args:
        jobs: List of job dicts with apply_url or canonical_url (mutated in place).
              Each job should have '_ats_token' set by the enrichment router.

    Returns:
        Number of jobs successfully enriched
    """
    if not jobs:
        return 0

    # Group by token to log progress
    by_token: Dict[str, List[Dict]] = {}
    for job in jobs:
        token = job.get('_ats_token') or job.get('source_identifier', '')
        if token:
            by_token.setdefault(token, []).append(job)

    enriched = 0
    for token, token_jobs in by_token.items():
        for job in token_jobs:
            url = job.get('canonical_url') or job.get('apply_url') or ''
            # Extract numeric job ID from URL path: /jobs/{job_id}
            match = re.search(r'/jobs/(\d+)', url)
            if not match:
                # Custom career sites (e.g. DoorDash): ID is the last numeric path segment
                # e.g. /jobs/senior-associate-strategy/7613763/
                match = re.search(r'/(\d{5,})/?$', url)
            if not match:
                continue
            job_id = match.group(1)

            try:
                resp = requests.get(
                    f'https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job_id}',
                    params={'content': 'true'},
                    timeout=10,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    content = data.get('content', '')
                    if content:
                        job['description_html'] = content
                        job['description_snippet'] = strip_html(content)[:500]
                        enriched += 1
                elif resp.status_code == 404:
                    logger.debug(f"Greenhouse job not found: {token}/{job_id}")
                else:
                    logger.debug(f"Greenhouse API {resp.status_code} for {token}/{job_id}")
            except Exception as e:
                logger.debug(f"Greenhouse enrich failed for {token}/{job_id}: {e}")

            time.sleep(0.3)  # Rate limit

    if enriched:
        logger.info(f"Enriched {enriched}/{len(jobs)} Greenhouse jobs with full descriptions")
    return enriched


# Backwards compatibility alias
def discover_greenhouse_jobs(company_token: str) -> List[Dict]:
    """Legacy alias for fetch_jobs."""
    return fetch_jobs(company_token)

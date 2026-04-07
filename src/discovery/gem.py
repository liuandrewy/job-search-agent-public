"""Gem ATS ingestion module.

Uses the Gem Job Board API to fetch postings:
  GET https://api.gem.com/job_board/v0/{token}/job_posts/

Returns full HTML + plain text descriptions, structured location,
departments, and employment type data.
"""

import time
from typing import List, Dict

import requests

from ..utils.logging_config import get_logger

logger = get_logger(__name__)

API_URL = 'https://api.gem.com/job_board/v0/{token}/job_posts/'

_EMPLOYMENT_TYPE_MAP = {
    'full_time': 'Full-time',
    'part_time': 'Part-time',
    'contract': 'Contract',
    'intern': 'Intern',
    'temporary': 'Temporary',
}


def fetch_jobs(token: str) -> List[Dict]:
    """Fetch all jobs from a Gem board.

    Args:
        token: Company board vanity slug (e.g., 'retool')

    Returns:
        List of job dicts with standardized schema
    """
    url = API_URL.format(token=token)

    try:
        response = requests.get(url, timeout=15)

        if response.status_code == 404:
            logger.warning(f"Gem board not found: {token}")
            return []

        response.raise_for_status()

        data = response.json()
        if not isinstance(data, list):
            logger.debug(f"Gem unexpected response for {token}: not a list")
            return []

        if not data:
            logger.debug(f"Gem board empty: {token}")
            return []

        return [transform_gem_job(job, token) for job in data]

    except requests.Timeout:
        logger.error(f"Timeout fetching Gem {token}")
        return []
    except requests.RequestException as e:
        logger.error(f"Request failed for Gem {token}: {e}")
        return []
    except Exception as e:
        logger.exception(f"Unexpected error for Gem {token}")
        return []


def transform_gem_job(job: dict, token: str) -> Dict:
    """Transform a Gem job post to the standard schema."""
    # Location: prefer location.name, fallback to office locations
    location_obj = job.get('location') or {}
    location = location_obj.get('name', '')
    if not location:
        offices = job.get('offices') or []
        office_locs = []
        for office in offices:
            loc = (office.get('location') or {}).get('name', '')
            if loc:
                office_locs.append(loc)
        location = '; '.join(office_locs)

    # Department: join department names
    departments = job.get('departments') or []
    department = ', '.join(d.get('name', '') for d in departments if d.get('name'))

    # Employment type mapping
    raw_type = job.get('employment_type', '')
    employment_type = _EMPLOYMENT_TYPE_MAP.get(raw_type) if raw_type else None

    # Description
    description_html = job.get('content', '')
    description_plain = job.get('content_plain') or ''

    return {
        'source': 'gem_api',
        'source_identifier': token,
        'company_token': token,
        'title': job.get('title', ''),
        'company_name': token.replace('-', ' ').title(),
        'location': location,
        'apply_url': job.get('absolute_url', ''),
        'description_html': description_html,
        'description_snippet': description_plain[:500],
        'department': department,
        'employment_type': employment_type,
        'is_remote': job.get('location_type') == 'remote',
        'posted_at': job.get('first_published_at'),
        'salary_min': None,
        'salary_max': None,
        'salary_currency': 'USD',
        'salary_text': None,
        'raw_payload': job,
    }


def fetch_jobs_for_companies(companies: List[Dict]) -> List[Dict]:
    """Fetch jobs for all Gem companies."""
    all_jobs = []
    for company in companies:
        if company.get('ats_provider') != 'gem':
            continue
        token = company.get('ats_token')
        if not token:
            continue
        logger.info(f"Fetching Gem: {token}")
        jobs = fetch_jobs(token)
        all_jobs.extend(jobs)
        time.sleep(0.5)
    return all_jobs

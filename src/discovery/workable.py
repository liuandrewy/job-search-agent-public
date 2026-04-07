"""Workable ATS ingestion module.

Uses the Workable Widget API to fetch job boards:
  GET https://apply.workable.com/api/v1/widget/accounts/{token}

Note: The widget API returns no job descriptions. Jobs will need
enrichment via the detail page or authenticated API.
"""

import time
from typing import List, Dict

import requests

from ..utils.logging_config import get_logger

logger = get_logger(__name__)

API_URL = 'https://apply.workable.com/api/v1/widget/accounts/{token}'


def fetch_jobs(token: str) -> List[Dict]:
    """Fetch all jobs from a Workable board via the Widget API.

    Retries up to 3 times on 429 rate limits with exponential backoff.

    Args:
        token: Company board slug (e.g., 'retool')

    Returns:
        List of job dicts with standardized schema
    """
    url = API_URL.format(token=token)
    max_retries = 3

    for attempt in range(max_retries):
        try:
            response = requests.get(url, timeout=15)

            if response.status_code == 429:
                wait = 2 ** attempt + 1  # 2s, 3s, 5s
                logger.warning(f"Workable {token}: 429 rate limit, retrying in {wait}s (attempt {attempt + 1}/{max_retries})")
                time.sleep(wait)
                continue

            if response.status_code == 404:
                logger.warning(f"Workable board not found: {token}")
                return []

            response.raise_for_status()

            data = response.json()

            # API returns {"name": "...", "jobs": [...]}
            if isinstance(data, dict):
                company_name = data.get('name') or token.replace('-', ' ').title()
                jobs = data.get('jobs', [])
            elif isinstance(data, list):
                company_name = token.replace('-', ' ').title()
                jobs = data
            else:
                logger.debug(f"Workable unexpected response for {token}")
                return []

            if not jobs:
                logger.debug(f"Workable board empty: {token}")
                return []

            return [transform_workable_job(job, token, company_name) for job in jobs]

        except requests.Timeout:
            logger.error(f"Timeout fetching Workable {token}")
            return []
        except requests.RequestException as e:
            logger.error(f"Request failed for Workable {token}: {e}")
            return []
        except Exception as e:
            logger.exception(f"Unexpected error for Workable {token}")
            return []

    # All retries exhausted (429s)
    logger.error(f"Workable {token}: exhausted {max_retries} retries on rate limit")
    return []


def transform_workable_job(job: dict, token: str, company_name: str = '') -> Dict:
    """Transform a Workable widget job to the standard schema."""
    # Location: top-level city/country (not nested)
    city = job.get('city', '')
    country = job.get('country', '')
    state = job.get('state', '')
    location = ', '.join(filter(None, [city, state, country]))

    is_remote = job.get('telecommuting', False)

    apply_url = job.get('application_url') or job.get('url') or ''

    if not company_name:
        company_name = token.replace('-', ' ').title()

    return {
        'source': 'workable_api',
        'source_identifier': token,
        'company_token': token,
        'title': job.get('title', ''),
        'company_name': company_name,
        'location': location,
        'apply_url': apply_url,
        'description_html': '',
        'description_snippet': '',
        'department': job.get('department', ''),
        'employment_type': job.get('employment_type') or None,
        'is_remote': is_remote,
        'posted_at': job.get('published_on'),
        'salary_min': None,
        'salary_max': None,
        'salary_currency': 'USD',
        'salary_text': None,
        'raw_payload': job,
    }


def fetch_jobs_for_companies(companies: List[Dict]) -> List[Dict]:
    """Fetch jobs for all Workable companies."""
    all_jobs = []
    for company in companies:
        if company.get('ats_provider') != 'workable':
            continue
        token = company.get('ats_token')
        if not token:
            continue
        logger.info(f"Fetching Workable: {token}")
        jobs = fetch_jobs(token)
        all_jobs.extend(jobs)
        time.sleep(0.5)
    return all_jobs

"""Recruitee ATS ingestion module.

Uses the Recruitee public careers site API:
  GET https://{token}.recruitee.com/api/offers

Note: Subdomain-based tokens — the slug IS the subdomain.
"""

import html
import re
import time
from typing import List, Dict

import requests

from ..utils.logging_config import get_logger

logger = get_logger(__name__)

API_URL = 'https://{token}.recruitee.com/api/offers'

_EMPLOYMENT_TYPE_MAP = {
    'full_time': 'Full-time',
    'part_time': 'Part-time',
    'contract': 'Contract',
    'freelance': 'Freelance',
    'internship': 'Internship',
    'temporary': 'Temporary',
}


def _strip_html(text):
    """Strip HTML tags and normalize whitespace."""
    if not text:
        return ''
    text = re.sub(r'<[^>]+>', ' ', text)
    text = html.unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


def fetch_jobs(token: str, _retries: int = 2, _backoff: float = 3.0) -> List[Dict]:
    """Fetch all jobs from a Recruitee board.

    Args:
        token: Company subdomain slug (e.g., 'acme-corp')
        _retries: Max retry attempts for 429/5xx errors
        _backoff: Base backoff seconds (doubled each retry)

    Returns:
        List of job dicts with standardized schema
    """
    url = API_URL.format(token=token)

    for attempt in range(_retries + 1):
        try:
            response = requests.get(url, timeout=15)

            if response.status_code == 404:
                logger.warning(f"Recruitee board not found: {token}")
                return []

            if response.status_code == 429 and attempt < _retries:
                delay = _backoff * (2 ** attempt)
                logger.warning(f"Recruitee {token}: 429 rate limit, retrying in {delay:.0f}s (attempt {attempt + 1}/{_retries})")
                time.sleep(delay)
                continue

            if response.status_code >= 500 and attempt < _retries:
                delay = _backoff * (2 ** attempt)
                logger.warning(f"Recruitee {token}: {response.status_code}, retrying in {delay:.0f}s (attempt {attempt + 1}/{_retries})")
                time.sleep(delay)
                continue

            response.raise_for_status()

            data = response.json()
            offers = data.get('offers', [])

            if not offers:
                logger.debug(f"Recruitee board empty: {token}")
                return []

            return [transform_recruitee_job(job, token) for job in offers]

        except requests.Timeout:
            if attempt < _retries:
                delay = _backoff * (2 ** attempt)
                logger.warning(f"Recruitee {token}: timeout, retrying in {delay:.0f}s (attempt {attempt + 1}/{_retries})")
                time.sleep(delay)
                continue
            logger.error(f"Timeout fetching Recruitee {token}")
            return []
        except requests.RequestException as e:
            logger.error(f"Request failed for Recruitee {token}: {e}")
            return []
        except Exception as e:
            logger.exception(f"Unexpected error for Recruitee {token}")
            return []

    return []


def transform_recruitee_job(job: dict, token: str) -> Dict:
    """Transform a Recruitee offer to the standard schema."""
    # Location
    city = job.get('city', '')
    country = job.get('country', '')
    location = ', '.join(filter(None, [city, country]))
    if not location:
        location = job.get('location', '')

    # Apply URL
    slug = job.get('slug') or str(job.get('id', ''))
    apply_url = f'https://{token}.recruitee.com/o/{slug}'

    # Description: combine description + requirements
    desc_html = job.get('description', '')
    req_html = job.get('requirements', '')
    description_html = desc_html
    if req_html:
        description_html = f'{desc_html}\n{req_html}' if desc_html else req_html
    description_snippet = _strip_html(description_html)[:500]

    # Employment type
    raw_type = job.get('employment_type_code', '')
    employment_type = _EMPLOYMENT_TYPE_MAP.get(raw_type) if raw_type else None

    # Posted date
    posted_at = job.get('published_at') or job.get('created_at')

    # Salary
    salary_min = job.get('salary_min_amount')
    salary_max = job.get('salary_max_amount')
    salary_currency = job.get('salary_currency', 'USD')
    if salary_min is not None:
        salary_min = int(salary_min)
    if salary_max is not None:
        salary_max = int(salary_max)

    return {
        'source': 'recruitee_api',
        'source_identifier': token,
        'company_token': token,
        'title': job.get('title', ''),
        'company_name': token.replace('-', ' ').title(),
        'location': location,
        'apply_url': apply_url,
        'description_html': description_html,
        'description_snippet': description_snippet,
        'department': job.get('department', ''),
        'employment_type': employment_type,
        'is_remote': job.get('remote', False),
        'posted_at': posted_at,
        'salary_min': salary_min,
        'salary_max': salary_max,
        'salary_currency': salary_currency,
        'salary_text': None,
        'raw_payload': job,
    }


def fetch_jobs_for_companies(companies: List[Dict]) -> List[Dict]:
    """Fetch jobs for all Recruitee companies."""
    all_jobs = []
    for company in companies:
        if company.get('ats_provider') != 'recruitee':
            continue
        token = company.get('ats_token')
        if not token:
            continue
        logger.info(f"Fetching Recruitee: {token}")
        jobs = fetch_jobs(token)
        all_jobs.extend(jobs)
        time.sleep(0.5)
    return all_jobs

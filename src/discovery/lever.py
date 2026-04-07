"""Lever ATS direct API module.

API Docs: https://github.com/lever/postings-api
"""

import time
from typing import List, Dict, Optional

import requests

from ..utils.logging_config import get_logger

logger = get_logger(__name__)


def fetch_jobs(token: str, _retries: int = 2, _backoff: float = 3.0) -> List[Dict]:
    """
    Fetch all jobs from a Lever board.

    Retries on 500 errors and timeouts with exponential backoff to handle
    transient failures from the Lever API under concurrent load.

    Args:
        token: Company token (e.g., 'bumbleinc')

    Returns:
        List of job dicts with standardized schema
    """
    url = f'https://api.lever.co/v0/postings/{token}'
    params = {'mode': 'json'}

    for attempt in range(_retries + 1):
        try:
            response = requests.get(url, params=params, timeout=10)

            if response.status_code == 404:
                logger.warning(f"Lever board not found: {token}")
                return []

            if response.status_code >= 500 and attempt < _retries:
                delay = _backoff * (2 ** attempt)
                logger.warning(f"Lever {token}: {response.status_code}, retrying in {delay:.0f}s (attempt {attempt + 1}/{_retries})")
                time.sleep(delay)
                continue

            response.raise_for_status()
            jobs = response.json()

            if not isinstance(jobs, list):
                logger.warning(f"Unexpected Lever response format for {token}")
                return []

            return [transform_lever_job(job, token) for job in jobs]

        except requests.Timeout:
            if attempt < _retries:
                delay = _backoff * (2 ** attempt)
                logger.warning(f"Lever {token}: timeout, retrying in {delay:.0f}s (attempt {attempt + 1}/{_retries})")
                time.sleep(delay)
                continue
            logger.error(f"Timeout fetching Lever {token} (after {_retries} retries)")
            return []
        except requests.RequestException as e:
            logger.error(f"Request failed for Lever {token}: {e}")
            return []
        except Exception as e:
            logger.exception(f"Unexpected error for Lever {token}")
            return []

    return []


def fetch_jobs_for_companies(companies: List[Dict]) -> List[Dict]:
    """
    Fetch jobs for all Lever companies.

    Args:
        companies: List of company dicts with ats_token

    Returns:
        Combined list of all jobs
    """
    all_jobs = []

    for company in companies:
        if company.get('ats_provider') != 'lever':
            continue

        token = company.get('ats_token')
        if not token:
            continue

        logger.info(f"Fetching Lever: {token}")
        jobs = fetch_jobs(token)
        all_jobs.extend(jobs)

        # Rate limiting
        time.sleep(0.5)

    return all_jobs


def transform_lever_job(job: dict, token: str) -> Dict:
    """
    Transform Lever API response to standard schema.

    Args:
        job: Raw job from Lever API
        token: Company token for attribution

    Returns:
        Standardized job dict
    """
    from .salary_parser import parse_lever_salary

    # Lever stores metadata in categories
    categories = job.get('categories', {}) if isinstance(job.get('categories'), dict) else {}
    location = categories.get('location', '')

    # Extract department and team (Lever separates these)
    department = categories.get('department', '')
    team = categories.get('team', '')

    # Employment type / commitment
    commitment = categories.get('commitment', '')  # Full-time, Part-time, etc.

    # Description can be in different fields
    description = job.get('descriptionPlain', '') or job.get('description', '')

    # Posted date
    posted_at = job.get('createdAt')
    if posted_at and isinstance(posted_at, int):
        # Lever uses milliseconds timestamp
        from datetime import datetime, timezone
        posted_at = datetime.fromtimestamp(posted_at / 1000, tz=timezone.utc).isoformat()

    # Parse salary
    salary = parse_lever_salary(categories)

    # Check workplaceType for remote (Lever has it at job level, not in categories)
    workplace = (job.get('workplaceType', '') or '').lower()
    is_remote = 'remote' in workplace or 'remote' in location.lower()

    return {
        'source': 'lever_api',
        'source_identifier': token,
        'company_token': token,
        'title': job.get('text', ''),
        'company_name': token.replace('-', ' ').title(),
        'location': location,
        'apply_url': job.get('hostedUrl', ''),
        'description_html': job.get('description', ''),
        'description_snippet': description[:500] if description else '',
        'department': department or team,
        'team': team,
        'employment_type': commitment or 'Full-time',
        'is_remote': is_remote,
        'posted_at': posted_at,
        'salary_min': salary.get('salary_min'),
        'salary_max': salary.get('salary_max'),
        'salary_currency': salary.get('salary_currency'),
        'salary_text': salary.get('salary_text'),
        'raw_payload': job
    }


def get_lever_api_url(company_token: str) -> str:
    """
    Build the Lever API URL for a company.

    Args:
        company_token: Company's Lever board token

    Returns:
        Full API URL string
    """
    return f"https://api.lever.co/v0/postings/{company_token}"


def enrich_lever_descriptions(jobs: List[Dict]) -> int:
    """Fetch full descriptions for Lever jobs in-place via per-job API.

    For each job, extracts the company token and job ID from the URL,
    then fetches the individual posting endpoint to get description HTML.

    Args:
        jobs: List of job dicts with apply_url or canonical_url (mutated in place).
              Each job should have '_ats_token' set by the enrichment router.

    Returns:
        Number of jobs successfully enriched
    """
    if not jobs:
        return 0

    enriched = 0
    for job in jobs:
        token = job.get('_ats_token') or job.get('source_identifier', '')
        if not token:
            continue

        url = job.get('canonical_url') or job.get('apply_url') or ''
        # Extract job ID: last path segment of lever URL
        # e.g. https://jobs.lever.co/company/abc-123-def
        parts = url.rstrip('/').split('/')
        if len(parts) < 2:
            continue
        job_id = parts[-1]
        if not job_id or job_id == token:
            continue

        try:
            resp = requests.get(
                f'https://api.lever.co/v0/postings/{token}/{job_id}',
                timeout=10,
            )
            if resp.status_code == 200:
                data = resp.json()
                # Lever returns description as HTML in 'description' field
                desc_html = data.get('description', '')
                desc_plain = data.get('descriptionPlain', '')
                if desc_html or desc_plain:
                    job['description_html'] = desc_html or desc_plain
                    job['description_snippet'] = (desc_plain or desc_html)[:500]
                    enriched += 1
            elif resp.status_code == 404:
                logger.debug(f"Lever job not found: {token}/{job_id}")
            else:
                logger.debug(f"Lever API {resp.status_code} for {token}/{job_id}")
        except Exception as e:
            logger.debug(f"Lever enrich failed for {token}/{job_id}: {e}")

        time.sleep(0.3)  # Rate limit

    if enriched:
        logger.info(f"Enriched {enriched}/{len(jobs)} Lever jobs with full descriptions")
    return enriched


# Backwards compatibility alias
def discover_lever_jobs(company_token: str) -> List[Dict]:
    """Legacy alias for fetch_jobs."""
    return fetch_jobs(company_token)

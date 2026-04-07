"""Pinpoint ATS ingestion module.

Uses the Pinpoint postings JSON endpoint:
  GET https://{token}.pinpointhq.com/postings.json

Note: Subdomain-based tokens — the slug IS the subdomain.
Includes structured compensation data.
"""

import html
import re
import time
from typing import List, Dict

import requests

from ..utils.logging_config import get_logger

logger = get_logger(__name__)

API_URL = 'https://{token}.pinpointhq.com/postings.json'


def _strip_html(text):
    """Strip HTML tags and normalize whitespace."""
    if not text:
        return ''
    text = re.sub(r'<[^>]+>', ' ', text)
    text = html.unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


def fetch_jobs(token: str) -> List[Dict]:
    """Fetch all jobs from a Pinpoint board.

    Args:
        token: Company subdomain slug (e.g., 'acme-corp')

    Returns:
        List of job dicts with standardized schema
    """
    url = API_URL.format(token=token)

    try:
        response = requests.get(url, timeout=15)

        if response.status_code == 404:
            logger.warning(f"Pinpoint board not found: {token}")
            return []

        response.raise_for_status()

        data = response.json()
        postings = data.get('data', [])

        if not postings:
            logger.debug(f"Pinpoint board empty: {token}")
            return []

        return [transform_pinpoint_job(job, token) for job in postings]

    except requests.Timeout:
        logger.error(f"Timeout fetching Pinpoint {token}")
        return []
    except requests.RequestException as e:
        logger.error(f"Request failed for Pinpoint {token}: {e}")
        return []
    except Exception as e:
        logger.exception(f"Unexpected error for Pinpoint {token}")
        return []


def transform_pinpoint_job(job: dict, token: str) -> Dict:
    """Transform a Pinpoint posting to the standard schema."""
    # Location
    location_obj = job.get('location') or {}
    location = location_obj.get('name', '')

    # Remote detection
    is_remote = bool(location and 'remote' in location.lower())

    # Remote detection from workplace_type field
    workplace_type = job.get('workplace_type', '')
    if workplace_type:
        is_remote = is_remote or workplace_type.lower() == 'remote'

    # Apply URL — prefer the url field from API
    apply_url = job.get('url') or job.get('path') or f'https://{token}.pinpointhq.com/en/postings/{job.get("id", "")}'

    # Description — combine description + key_responsibilities + skills
    sections = []
    for field in ['description', 'key_responsibilities', 'skills_knowledge_expertise', 'benefits']:
        val = job.get(field, '')
        if val:
            header = job.get(f'{field}_header', '')
            if header:
                sections.append(f'<h3>{header}</h3>\n{val}')
            else:
                sections.append(val)
    description_html = '\n'.join(sections)
    description_snippet = _strip_html(description_html)[:500]

    # Department — from job.job if nested, or direct
    dept_obj = job.get('department') or {}
    department = dept_obj.get('name', '') if isinstance(dept_obj, dict) else str(dept_obj)

    # Compensation — structured fields at top level
    salary_min = job.get('compensation_minimum')
    salary_max = job.get('compensation_maximum')
    salary_currency = job.get('compensation_currency', 'USD') or 'USD'
    salary_text = job.get('compensation')
    if isinstance(salary_text, dict):
        salary_text = salary_text.get('summary')
    if salary_min is not None:
        try:
            salary_min = int(float(salary_min))
        except (ValueError, TypeError):
            salary_min = None
    if salary_max is not None:
        try:
            salary_max = int(float(salary_max))
        except (ValueError, TypeError):
            salary_max = None

    return {
        'source': 'pinpoint_api',
        'source_identifier': token,
        'company_token': token,
        'title': job.get('title', ''),
        'company_name': token.replace('-', ' ').title(),
        'location': location,
        'apply_url': apply_url,
        'description_html': description_html,
        'description_snippet': description_snippet,
        'department': department,
        'employment_type': job.get('employment_type') or None,
        'is_remote': is_remote,
        'posted_at': job.get('published_at'),
        'salary_min': salary_min,
        'salary_max': salary_max,
        'salary_currency': salary_currency,
        'salary_text': salary_text,
        'raw_payload': job,
    }


def fetch_jobs_for_companies(companies: List[Dict]) -> List[Dict]:
    """Fetch jobs for all Pinpoint companies."""
    all_jobs = []
    for company in companies:
        if company.get('ats_provider') != 'pinpoint':
            continue
        token = company.get('ats_token')
        if not token:
            continue
        logger.info(f"Fetching Pinpoint: {token}")
        jobs = fetch_jobs(token)
        all_jobs.extend(jobs)
        time.sleep(0.5)
    return all_jobs

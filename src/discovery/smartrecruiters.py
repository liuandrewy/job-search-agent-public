"""SmartRecruiters ATS public API module.

API Docs: https://developers.smartrecruiters.com/docs/posting-api
Public endpoint — no auth required.
"""

import html as html_module
import re
from typing import List, Dict

import requests

from ..utils.logging_config import get_logger

logger = get_logger(__name__)

BASE_URL = 'https://api.smartrecruiters.com/v1/companies'
PAGE_SIZE = 100


def fetch_jobs(token: str) -> List[Dict]:
    """
    Fetch all jobs from a SmartRecruiters company board.

    Paginates through all postings. Returns standardized job dicts.

    Args:
        token: Company identifier (e.g., 'servicenow')

    Returns:
        List of job dicts with standardized schema
    """
    url = f'{BASE_URL}/{token}/postings'
    all_jobs = []
    offset = 0

    try:
        while True:
            params = {'limit': PAGE_SIZE, 'offset': offset}
            response = requests.get(url, params=params, timeout=15)

            if response.status_code == 404:
                logger.warning(f"SmartRecruiters board not found: {token}")
                return []

            response.raise_for_status()
            data = response.json()

            postings = data.get('content', [])
            all_jobs.extend(postings)

            total = data.get('totalFound', 0)
            offset += PAGE_SIZE
            if offset >= total:
                break

        logger.info(f"SmartRecruiters {token}: fetched {len(all_jobs)} postings")
        return [transform_job(job, token) for job in all_jobs]

    except requests.Timeout:
        logger.error(f"Timeout fetching SmartRecruiters {token}")
        return []
    except requests.RequestException as e:
        logger.error(f"Request failed for SmartRecruiters {token}: {e}")
        return []
    except Exception as e:
        logger.exception(f"Unexpected error for SmartRecruiters {token}")
        return []


def fetch_jobs_for_companies(companies: List[Dict]) -> List[Dict]:
    """
    Fetch jobs for all SmartRecruiters companies.

    Args:
        companies: List of company dicts with ats_token

    Returns:
        Combined list of all jobs
    """
    all_jobs = []
    for company in companies:
        if company.get('ats_provider') != 'smartrecruiters':
            continue
        token = company.get('ats_token')
        if not token:
            continue
        logger.info(f"Fetching SmartRecruiters: {token}")
        jobs = fetch_jobs(token)
        all_jobs.extend(jobs)
    return all_jobs


def transform_job(posting: dict, token: str) -> Dict:
    """
    Transform SmartRecruiters posting to standard schema.

    Args:
        posting: Raw posting from SmartRecruiters API
        token: Company token for attribution

    Returns:
        Standardized job dict
    """
    # Location
    loc = posting.get('location', {})
    city = loc.get('city', '')
    region = loc.get('region', '')
    country = loc.get('country', '')
    location = ', '.join(filter(None, [city, region])) or country or ''
    location_lower = location.lower()
    is_remote = any(kw in location_lower for kw in ['remote', 'anywhere', 'distributed'])

    # Department
    dept = posting.get('department', {})
    department = dept.get('label', '') if isinstance(dept, dict) else ''

    # Description — build from jobAd sections
    sections = posting.get('jobAd', {}).get('sections', {})
    desc_parts = []
    for key in ('jobDescription', 'qualifications', 'additionalInformation'):
        sec = sections.get(key, {})
        if sec.get('text'):
            desc_parts.append(sec['text'])
    description_html = '\n\n'.join(desc_parts)
    description_snippet = strip_html(description_html)[:500]

    # Company name from posting (prefer over token slug)
    company_obj = posting.get('company', {})
    company_name = company_obj.get('name', '') or token.replace('-', ' ').title()

    # Apply URL
    job_id = posting.get('id', '')
    apply_url = f'https://careers.smartrecruiters.com/{token}/{job_id}'

    # Posted date
    posted_at = posting.get('releasedDate') or posting.get('createdOn')

    return {
        'source': 'smartrecruiters_api',
        'source_identifier': token,
        'company_token': token,
        'title': posting.get('name', ''),
        'company_name': company_name,
        'location': location,
        'apply_url': apply_url,
        'description_html': description_html,
        'description_snippet': description_snippet,
        'department': department,
        'posted_at': posted_at,
        'employment_type': 'Full-time',
        'is_remote': is_remote,
        'salary_min': None,
        'salary_max': None,
        'salary_currency': None,
        'salary_text': None,
        'raw_payload': posting,
        'external_id': job_id,
    }


def strip_html(html: str) -> str:
    """Remove HTML tags and decode entities from string."""
    if not html:
        return ''
    clean = re.sub(r'<[^>]+>', ' ', html)
    clean = html_module.unescape(clean)
    clean = re.sub(r'\s+', ' ', clean)
    return clean.strip()

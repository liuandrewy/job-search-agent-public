"""Ashby ATS ingestion module (Posting API).

Uses the Ashby Posting API to fetch job boards:
  GET https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true

Falls back to scraping window.__appData from the public board page when
the Posting API is disabled (DisableUnauthenticatedJobPostingApi feature flag).
"""

import json
import re
import time
from typing import List, Dict, Optional

import requests

from ..utils.logging_config import get_logger

logger = get_logger(__name__)


POSTING_API_URL = 'https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true'
PUBLIC_BOARD_URL = 'https://jobs.ashbyhq.com/{token}'


def fetch_jobs(token: str) -> List[Dict]:
    """Fetch all jobs from an Ashby board via the Posting API.

    Falls back to scraping the public board page if the Posting API returns 404
    (some orgs disable the unauthenticated API).

    Args:
        token: Company board slug (e.g., 'athena-intelligence')

    Returns:
        List of job dicts with standardized schema
    """
    url = POSTING_API_URL.format(token=token)

    try:
        response = requests.get(url, timeout=30)

        if response.status_code == 404:
            logger.info(f"Ashby Posting API disabled for {token}, trying public board fallback")
            return _fetch_jobs_from_public_board(token)

        response.raise_for_status()

        data = response.json()
        jobs = data.get('jobs', [])

        if not jobs:
            logger.debug(f"Ashby board empty or inactive: {token}")
            return []

        return [transform_ashby_job(job, token) for job in jobs]

    except requests.Timeout:
        logger.error(f"Timeout fetching Ashby {token}")
        return []
    except requests.RequestException as e:
        logger.error(f"Request failed for Ashby {token}: {e}")
        return []
    except Exception as e:
        logger.exception(f"Unexpected error for Ashby {token}")
        return []


def _fetch_jobs_from_public_board(token: str) -> List[Dict]:
    """Fallback: scrape job listings from the public board page's embedded data.

    Ashby boards with DisableUnauthenticatedJobPostingApi embed all job data
    in window.__appData on the public page.

    Note: This fallback provides listing metadata (title, location, team) but
    NOT full descriptions. Jobs will need enrichment for descriptions.
    """
    url = PUBLIC_BOARD_URL.format(token=token)

    try:
        response = requests.get(url, timeout=30)
        if response.status_code != 200:
            logger.warning(f"Ashby public board also unavailable for {token}: HTTP {response.status_code}")
            return []

        match = re.search(r'window\.__appData\s*=\s*(\{.*?\})\s*;', response.text, re.DOTALL)
        if not match:
            logger.warning(f"Ashby board not found: {token}")
            return []

        app_data = json.loads(match.group(1))
        job_board = app_data.get('jobBoard') or {}
        postings = job_board.get('jobPostings', [])
        org_name = (app_data.get('organization') or {}).get('name') or token.replace('-', ' ').title()

        if not postings:
            logger.debug(f"Ashby public board empty: {token}")
            return []

        jobs = [_transform_public_board_job(p, token, org_name) for p in postings if p.get('isListed')]
        logger.info(f"Ashby public board fallback: {token} returned {len(jobs)} jobs")
        return jobs

    except (json.JSONDecodeError, KeyError) as e:
        logger.error(f"Failed to parse Ashby public board data for {token}: {e}")
        return []
    except requests.RequestException as e:
        logger.error(f"Request failed for Ashby public board {token}: {e}")
        return []


def _transform_public_board_job(posting: dict, token: str, org_name: str) -> Dict:
    """Transform a public board jobPosting to the standard schema."""
    salary_text = posting.get('compensationTierSummary')

    return {
        'source': 'ashby_api',
        'source_identifier': token,
        'company_token': token,
        'title': posting.get('title', ''),
        'company_name': org_name,
        'location': posting.get('locationName', ''),
        'apply_url': f'https://jobs.ashbyhq.com/{token}/{posting.get("id", "")}',
        'description_html': '',
        'description_snippet': '',
        'department': posting.get('departmentName', ''),
        'team': posting.get('teamName', ''),
        'employment_type': posting.get('employmentType') or None,
        'is_remote': posting.get('workplaceType') == 'Remote',
        'posted_at': posting.get('publishedDate'),
        'salary_min': None,
        'salary_max': None,
        'salary_currency': 'USD',
        'salary_text': salary_text,
        'raw_payload': posting,
    }


def fetch_jobs_for_companies(companies: List[Dict]) -> List[Dict]:
    """Fetch jobs for all Ashby companies.

    Args:
        companies: List of company dicts with ats_token

    Returns:
        Combined list of all jobs
    """
    all_jobs = []

    for company in companies:
        if company.get('ats_provider') != 'ashby':
            continue

        token = company.get('ats_token')
        if not token:
            continue

        logger.info(f"Fetching Ashby: {token}")
        jobs = fetch_jobs(token)
        all_jobs.extend(jobs)

        # Rate limiting
        time.sleep(0.5)

    return all_jobs


def _parse_posting_api_compensation(compensation: Optional[dict]) -> Dict:
    """Extract structured salary data from the Posting API compensation object.

    Prefers structured ``summaryComponents`` (Salary type) over free-text
    fallback via ``salary_parser.parse_salary_text``.

    Args:
        compensation: The ``compensation`` dict from a Posting API job, or None.

    Returns:
        Dict with salary_min, salary_max, salary_currency, salary_text
    """
    empty = {'salary_min': None, 'salary_max': None, 'salary_currency': 'USD', 'salary_text': None}

    if not compensation:
        return empty

    salary_text = (
        compensation.get('compensationTierSummary')
        or compensation.get('scrapeableCompensationSalarySummary')
    )

    # Prefer structured summaryComponents (look for Salary, not Equity)
    for comp in compensation.get('summaryComponents', []):
        if comp.get('compensationType') == 'Salary':
            return {
                'salary_min': comp.get('minValue'),
                'salary_max': comp.get('maxValue'),
                'salary_currency': comp.get('currencyCode', 'USD'),
                'salary_text': salary_text,
            }

    # Fallback: parse the human-readable text
    if salary_text:
        from .salary_parser import parse_salary_text
        result = parse_salary_text(salary_text)
        return result

    return empty


def transform_ashby_job(job: dict, token: str) -> Dict:
    """Transform a Posting API job object to the standard schema.

    Args:
        job: Raw job dict from the Posting API
        token: Company board slug for attribution

    Returns:
        Standardized job dict
    """
    salary = _parse_posting_api_compensation(job.get('compensation'))

    description_plain = job.get('descriptionPlain') or ''

    return {
        'source': 'ashby_api',
        'source_identifier': token,
        'company_token': token,
        'title': job.get('title', ''),
        'company_name': token.replace('-', ' ').title(),
        'location': job.get('location', ''),
        'apply_url': job.get('jobUrl', ''),
        'description_html': job.get('descriptionHtml', ''),
        'description_snippet': description_plain[:500],
        'department': job.get('department', ''),
        'team': job.get('team', ''),
        'employment_type': job.get('employmentType') or None,
        'is_remote': job.get('isRemote', False),
        'posted_at': job.get('publishedAt'),
        'salary_min': salary.get('salary_min'),
        'salary_max': salary.get('salary_max'),
        'salary_currency': salary.get('salary_currency'),
        'salary_text': salary.get('salary_text'),
        'raw_payload': job,
    }

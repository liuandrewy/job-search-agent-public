"""The Muse job aggregator module.

Uses The Muse public API to fetch Strategy & Ops jobs:
  GET https://www.themuse.com/api/public/jobs

This is an aggregator (not an ATS) — no token parameter.
Rate limit: 500 req/hr unregistered.
"""

import html
import re
import time
from typing import List, Dict

import requests

from ..utils.logging_config import get_logger

logger = get_logger(__name__)

API_URL = 'https://www.themuse.com/api/public/jobs'


def _strip_html(text):
    """Strip HTML tags and normalize whitespace."""
    if not text:
        return ''
    text = re.sub(r'<[^>]+>', ' ', text)
    text = html.unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


def fetch_jobs(max_pages: int = 10) -> List[Dict]:
    """Fetch Strategy & Ops jobs from The Muse.

    Args:
        max_pages: Maximum number of pages to fetch (0-indexed)

    Returns:
        List of job dicts with standardized schema
    """
    all_jobs = []
    page = 0

    while page < max_pages:
        try:
            response = requests.get(
                API_URL,
                params={
                    'category': 'Business Operations',
                    'level': ['Mid Level', 'Senior Level'],
                    'page': page,
                },
                timeout=15,
            )

            if response.status_code != 200:
                logger.error(f"The Muse API returned {response.status_code} on page {page}")
                break

            data = response.json()
            results = data.get('results', [])
            page_count = data.get('page_count', 0)

            if not results:
                break

            for job in results:
                transformed = transform_muse_job(job)
                if transformed:
                    all_jobs.append(transformed)

            page += 1
            if page >= page_count:
                break

            time.sleep(0.5)

        except requests.Timeout:
            logger.error(f"Timeout fetching The Muse page {page}")
            break
        except requests.RequestException as e:
            logger.error(f"Request failed for The Muse page {page}: {e}")
            break
        except Exception as e:
            logger.exception(f"Unexpected error for The Muse page {page}")
            break

    logger.info(f"The Muse: fetched {len(all_jobs)} jobs from {page} pages")
    return all_jobs


def transform_muse_job(job: dict) -> Dict:
    """Transform a Muse job result to the standard schema."""
    # Company
    company = job.get('company') or {}
    company_name = company.get('name', 'Unknown')
    company_token = company.get('short_name', '')

    # Locations
    locations = job.get('locations') or []
    location_names = [loc.get('name', '') for loc in locations if loc.get('name')]
    location = '; '.join(location_names)

    # Remote detection
    is_remote = any(
        'flexible' in name.lower() or 'remote' in name.lower()
        for name in location_names
    )

    # Apply URL
    refs = job.get('refs') or {}
    apply_url = refs.get('landing_page', '')

    # Description
    description_html = job.get('contents', '')
    description_snippet = _strip_html(description_html)[:500]

    # Department from categories
    categories = job.get('categories') or []
    department = ', '.join(c.get('name', '') for c in categories if c.get('name'))

    return {
        'source': 'themuse',
        'source_identifier': 'themuse',
        'company_token': company_token,
        'title': job.get('name', ''),
        'company_name': company_name,
        'location': location,
        'apply_url': apply_url,
        'description_html': description_html,
        'description_snippet': description_snippet,
        'department': department,
        'employment_type': None,
        'is_remote': is_remote,
        'posted_at': job.get('publication_date'),
        'salary_min': None,
        'salary_max': None,
        'salary_currency': 'USD',
        'salary_text': None,
        'raw_payload': job,
    }

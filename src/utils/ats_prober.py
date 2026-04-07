"""ATS board prober for company discovery.

Probes Greenhouse, Lever, and Ashby APIs to determine whether a company
has an active job board on one of these platforms.
"""

import time
import logging
from typing import Dict, List, Optional

import requests

from .slug_generator import SLUG_BLOCKLIST

logger = logging.getLogger(__name__)

_PROBE_TIMEOUT = 5  # seconds per HTTP request
_PROBE_DELAY = 0.3  # seconds between requests


def probe_company(slugs: List[str]) -> Optional[Dict]:
    """Probe ATS APIs to find a matching job board for the given slugs.

    Tries each slug against Greenhouse, Lever, Ashby, then SmartRecruiters.
    Stops on the first match (board must have >0 active jobs).

    Args:
        slugs: List of possible board slugs to try.

    Returns:
        Dict with keys 'provider', 'token', 'board_name', 'job_count'
        if a match is found, or None.
    """
    for slug in slugs:
        if slug in SLUG_BLOCKLIST:
            continue

        # Try Greenhouse
        result = _probe_greenhouse(slug)
        if result:
            return result

        # Try Lever
        result = _probe_lever(slug)
        if result:
            return result

        # Try Ashby
        result = _probe_ashby(slug)
        if result:
            return result

        # Try SmartRecruiters
        result = _probe_smartrecruiters(slug)
        if result:
            return result

        # Try Workable
        result = _probe_workable(slug)
        if result:
            return result

        # Try Gem
        result = _probe_gem(slug)
        if result:
            return result

        # Try Recruitee
        result = _probe_recruitee(slug)
        if result:
            return result

        # Try Pinpoint
        result = _probe_pinpoint(slug)
        if result:
            return result

    return None


def _probe_greenhouse(slug: str) -> Optional[Dict]:
    """Check if a Greenhouse board exists with active jobs."""
    try:
        resp = requests.get(
            f'https://boards-api.greenhouse.io/v1/boards/{slug}/jobs',
            timeout=_PROBE_TIMEOUT,
        )
        time.sleep(_PROBE_DELAY)

        if resp.status_code != 200:
            return None

        data = resp.json()
        jobs = data.get('jobs', [])
        if not jobs:
            return None

        # Get the board's authoritative name
        board_name = slug
        try:
            info_resp = requests.get(
                f'https://boards-api.greenhouse.io/v1/boards/{slug}',
                timeout=_PROBE_TIMEOUT,
            )
            time.sleep(_PROBE_DELAY)
            if info_resp.status_code == 200:
                board_name = info_resp.json().get('name', slug)
        except Exception:
            pass

        logger.info(f"Greenhouse match: {slug} ({board_name}, {len(jobs)} jobs)")
        return {
            'provider': 'greenhouse',
            'token': slug,
            'board_name': board_name,
            'job_count': len(jobs),
        }
    except (requests.RequestException, ValueError):
        time.sleep(_PROBE_DELAY)
        return None


def _probe_lever(slug: str) -> Optional[Dict]:
    """Check if a Lever board exists with active jobs."""
    try:
        resp = requests.get(
            f'https://api.lever.co/v0/postings/{slug}?mode=json',
            timeout=_PROBE_TIMEOUT,
        )
        time.sleep(_PROBE_DELAY)

        if resp.status_code != 200:
            return None

        data = resp.json()
        if not isinstance(data, list) or not data:
            return None

        logger.info(f"Lever match: {slug} ({len(data)} jobs)")
        return {
            'provider': 'lever',
            'token': slug,
            'board_name': slug,
            'job_count': len(data),
        }
    except (requests.RequestException, ValueError):
        time.sleep(_PROBE_DELAY)
        return None


def _probe_ashby(slug: str) -> Optional[Dict]:
    """Check if an Ashby board exists with job postings."""
    try:
        resp = requests.get(
            f'https://jobs.ashbyhq.com/{slug}',
            timeout=_PROBE_TIMEOUT,
            headers={'User-Agent': 'Mozilla/5.0'},
            allow_redirects=False,
        )
        time.sleep(_PROBE_DELAY)

        if resp.status_code != 200:
            return None

        if 'jobPostings' not in resp.text:
            return None

        logger.info(f"Ashby match: {slug}")
        return {
            'provider': 'ashby',
            'token': slug,
            'board_name': slug,
            'job_count': 0,  # Ashby doesn't expose count easily
        }
    except (requests.RequestException, ValueError):
        time.sleep(_PROBE_DELAY)
        return None


def _probe_smartrecruiters(slug: str) -> Optional[Dict]:
    """Check if a SmartRecruiters board exists with active jobs."""
    try:
        resp = requests.get(
            f'https://api.smartrecruiters.com/v1/companies/{slug}/postings',
            params={'limit': 1},
            timeout=_PROBE_TIMEOUT,
        )
        time.sleep(_PROBE_DELAY)

        if resp.status_code != 200:
            return None

        data = resp.json()
        total = data.get('totalFound', 0)
        if total == 0:
            return None

        logger.info(f"SmartRecruiters match: {slug} ({total} jobs)")
        return {
            'provider': 'smartrecruiters',
            'token': slug,
            'board_name': slug,
            'job_count': total,
        }
    except (requests.RequestException, ValueError):
        time.sleep(_PROBE_DELAY)
        return None


def _probe_workable(slug: str) -> Optional[Dict]:
    """Check if a Workable board exists with active jobs."""
    try:
        resp = requests.get(
            f'https://apply.workable.com/api/v1/widget/accounts/{slug}',
            timeout=_PROBE_TIMEOUT,
        )
        time.sleep(_PROBE_DELAY)

        if resp.status_code != 200:
            return None

        data = resp.json()
        # API returns {"name": "...", "jobs": [...]}
        if isinstance(data, dict):
            jobs = data.get('jobs', [])
            board_name = data.get('name', slug)
        elif isinstance(data, list):
            jobs = data
            board_name = slug
        else:
            return None

        if not jobs:
            return None

        logger.info(f"Workable match: {slug} ({board_name}, {len(jobs)} jobs)")
        return {
            'provider': 'workable',
            'token': slug,
            'board_name': board_name,
            'job_count': len(jobs),
        }
    except (requests.RequestException, ValueError):
        time.sleep(_PROBE_DELAY)
        return None


def _probe_gem(slug: str) -> Optional[Dict]:
    """Check if a Gem job board exists with active postings."""
    try:
        resp = requests.get(
            f'https://api.gem.com/job_board/v0/{slug}/job_posts/',
            timeout=_PROBE_TIMEOUT,
        )
        time.sleep(_PROBE_DELAY)

        if resp.status_code != 200:
            return None

        data = resp.json()
        if not isinstance(data, list) or not data:
            return None

        logger.info(f"Gem match: {slug} ({len(data)} jobs)")
        return {
            'provider': 'gem',
            'token': slug,
            'board_name': slug,
            'job_count': len(data),
        }
    except (requests.RequestException, ValueError):
        time.sleep(_PROBE_DELAY)
        return None


def _probe_recruitee(slug: str) -> Optional[Dict]:
    """Check if a Recruitee board exists with active offers."""
    try:
        resp = requests.get(
            f'https://{slug}.recruitee.com/api/offers',
            timeout=_PROBE_TIMEOUT,
        )
        time.sleep(_PROBE_DELAY)

        if resp.status_code != 200:
            return None

        data = resp.json()
        offers = data.get('offers', [])
        if not offers:
            return None

        logger.info(f"Recruitee match: {slug} ({len(offers)} jobs)")
        return {
            'provider': 'recruitee',
            'token': slug,
            'board_name': slug,
            'job_count': len(offers),
        }
    except (requests.RequestException, ValueError):
        time.sleep(_PROBE_DELAY)
        return None


def _probe_pinpoint(slug: str) -> Optional[Dict]:
    """Check if a Pinpoint board exists with active postings."""
    try:
        resp = requests.get(
            f'https://{slug}.pinpointhq.com/postings.json',
            timeout=_PROBE_TIMEOUT,
        )
        time.sleep(_PROBE_DELAY)

        if resp.status_code != 200:
            return None

        data = resp.json()
        postings = data.get('data', [])
        if not postings:
            return None

        logger.info(f"Pinpoint match: {slug} ({len(postings)} jobs)")
        return {
            'provider': 'pinpoint',
            'token': slug,
            'board_name': slug,
            'job_count': len(postings),
        }
    except (requests.RequestException, ValueError):
        time.sleep(_PROBE_DELAY)
        return None

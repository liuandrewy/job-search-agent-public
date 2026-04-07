"""Hacker News 'Who is Hiring' aggregator module.

Fetches the monthly "Ask HN: Who is Hiring?" thread and parses
job postings from top-level comments.

Uses two APIs:
  1. Algolia HN Search: find the latest thread
  2. HN Firebase API: fetch thread comments
"""

import html
import re
import time
from datetime import datetime, timezone
from typing import List, Dict, Optional

import requests

from ..utils.logging_config import get_logger

logger = get_logger(__name__)

ALGOLIA_URL = 'https://hn.algolia.com/api/v1/search'
FIREBASE_ITEM_URL = 'https://hacker-news.firebaseio.com/v0/item/{id}.json'


def _strip_html(text):
    """Strip HTML tags and normalize whitespace."""
    if not text:
        return ''
    text = re.sub(r'<[^>]+>', ' ', text)
    text = html.unescape(text)
    return re.sub(r'\s+', ' ', text).strip()


def fetch_jobs(max_comments: int = 300) -> List[Dict]:
    """Fetch jobs from the latest HN 'Who is Hiring' thread.

    Args:
        max_comments: Maximum number of top-level comments to process

    Returns:
        List of job dicts with standardized schema
    """
    thread_id = _find_latest_thread()
    if not thread_id:
        logger.warning("Could not find HN Who is Hiring thread")
        return []

    comments = _fetch_thread_comments(thread_id, max_comments)
    if not comments:
        logger.warning(f"No comments found in HN thread {thread_id}")
        return []

    jobs = []
    skipped = 0
    for comment in comments:
        parsed = parse_hn_comment(comment)
        if parsed:
            jobs.append(parsed)
        else:
            skipped += 1

    logger.info(f"HN Who is Hiring: parsed {len(jobs)} jobs, skipped {skipped} unparseable comments")
    return jobs


def _find_latest_thread() -> Optional[str]:
    """Search Algolia for the latest 'Who is Hiring' thread."""
    try:
        response = requests.get(
            ALGOLIA_URL,
            params={
                'query': '"Ask HN: Who is hiring"',
                'tags': 'ask_hn',
                'hitsPerPage': 5,
            },
            timeout=10,
        )
        response.raise_for_status()

        data = response.json()
        hits = data.get('hits', [])

        for hit in hits:
            title = hit.get('title', '')
            if 'who is hiring' in title.lower():
                return hit.get('objectID')

        return None

    except requests.Timeout:
        logger.error("Timeout searching Algolia for HN thread")
        return None
    except requests.RequestException as e:
        logger.error(f"Algolia search failed: {e}")
        return None


def _fetch_thread_comments(thread_id: str, max_comments: int) -> List[Dict]:
    """Fetch top-level comments from a HN thread."""
    try:
        url = FIREBASE_ITEM_URL.format(id=thread_id)
        response = requests.get(url, timeout=10)
        response.raise_for_status()

        thread = response.json()
        kids = thread.get('kids', [])

        if not kids:
            return []

        comments = []
        for kid_id in kids[:max_comments]:
            try:
                comment_url = FIREBASE_ITEM_URL.format(id=kid_id)
                resp = requests.get(comment_url, timeout=10)
                if resp.status_code == 200:
                    comment = resp.json()
                    if comment and not comment.get('deleted') and not comment.get('dead'):
                        comments.append(comment)
                time.sleep(0.1)
            except (requests.RequestException, ValueError):
                continue

        return comments

    except requests.Timeout:
        logger.error(f"Timeout fetching HN thread {thread_id}")
        return []
    except requests.RequestException as e:
        logger.error(f"Failed to fetch HN thread {thread_id}: {e}")
        return []


def parse_hn_comment(comment: dict) -> Optional[Dict]:
    """Parse a HN comment into a job posting.

    Expected format (first line):
        Company Name | Role Title | Location | Remote/Onsite | salary

    Args:
        comment: HN comment dict with 'text', 'id', 'time' fields

    Returns:
        Standardized job dict or None if unparseable
    """
    raw_text = comment.get('text', '')
    if not raw_text:
        return None

    plain_text = _strip_html(raw_text)
    if not plain_text:
        return None

    # Split first line by pipes
    first_line = plain_text.split('\n')[0] if '\n' in plain_text else plain_text.split('.')[0]
    segments = [s.strip() for s in first_line.split('|')]

    if len(segments) < 2:
        return None

    company_name = segments[0].strip()
    title = segments[1].strip()

    if not company_name or not title:
        return None

    location = segments[2].strip() if len(segments) > 2 else ''

    # Remote detection
    is_remote = any(
        'remote' in seg.lower()
        for seg in segments
    )

    # Company token (slug)
    company_token = re.sub(r'[^a-z0-9]+', '-', company_name.lower()).strip('-')

    # Timestamp
    unix_time = comment.get('time')
    posted_at = None
    if unix_time:
        posted_at = datetime.fromtimestamp(unix_time, tz=timezone.utc).isoformat()

    comment_id = comment.get('id', '')

    return {
        'source': 'hn_who_is_hiring',
        'source_identifier': 'hn_who_is_hiring',
        'company_token': company_token,
        'title': title,
        'company_name': company_name,
        'location': location,
        'apply_url': f'https://news.ycombinator.com/item?id={comment_id}',
        'description_html': raw_text,
        'description_snippet': plain_text[:500],
        'department': '',
        'employment_type': None,
        'is_remote': is_remote,
        'posted_at': posted_at,
        'salary_min': None,
        'salary_max': None,
        'salary_currency': 'USD',
        'salary_text': None,
        'raw_payload': comment,
    }

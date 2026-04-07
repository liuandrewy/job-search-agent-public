"""Authenticated Wellfound job discovery via __NEXT_DATA__ extraction.

Connects to the shared JobSearchBot Chrome instance via CDP, navigates to
each search page, and extracts job data from __NEXT_DATA__.

The user must log into Wellfound once in the JobSearchBot Chrome instance;
cookies persist across runs.
"""

import time
from typing import List, Dict, Optional

from src.discovery.wellfound import (
    _extract_from_next_data,
    _extract_from_html,
    SEARCH_PATHS,
)
from src.utils.chrome_cdp import ensure_chrome_cdp
from src.utils.logging_config import get_logger
from src.utils.source_parameters import get_param

logger = get_logger(__name__)

REQUEST_DELAY = get_param('wellfound', 'request_delay', default=3.0)
MAX_PAGES_PER_PATH = get_param('wellfound', 'max_pages', default=20)


def _get_page_count(html: str) -> int:
    """Extract total page count from __NEXT_DATA__ Apollo state."""
    import json
    import re
    try:
        match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
        if not match:
            return 1
        data = json.loads(match.group(1))
        apollo = data.get('props', {}).get('pageProps', {}).get('apolloState', {}).get('data', {})
        for key, value in apollo.items():
            if isinstance(value, dict) and value.get('__typename') == 'Query':
                for field_key, field_val in value.items():
                    if 'seoLandingPageJobSearchResults' in field_key and isinstance(field_val, dict):
                        return field_val.get('pageCount', 1)
    except Exception:
        pass
    return 1


def fetch_wellfound_authenticated(
    cookies: Optional[Dict[str, str]] = None,
    search_paths: Optional[List[str]] = None,
    request_delay: Optional[float] = None,
    max_pages: int = MAX_PAGES_PER_PATH,
) -> List[Dict]:
    """Fetch jobs from Wellfound using the shared Chrome browser via CDP.

    Args:
        cookies: Ignored (kept for API compat). Cookies come from Chrome.
        search_paths: List of URL paths to search. Defaults to SEARCH_PATHS.
        request_delay: Seconds between navigations. Defaults to 3.
        max_pages: Max pages to fetch per search path. Defaults to 5.

    Returns:
        List of job dicts in the standard wellfound schema.
    """
    from playwright.sync_api import sync_playwright

    # Read search paths from DB (source_parameters), fall back to hardcoded SEARCH_PATHS
    db_paths = get_param('wellfound', 'search_paths', default=None)
    paths = search_paths or db_paths or SEARCH_PATHS
    delay = request_delay if request_delay is not None else REQUEST_DELAY

    cdp_url = ensure_chrome_cdp()

    all_jobs = []
    seen_urls = set()
    nav_count = 0

    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()

        try:
            for path in paths:
                page_num = 1
                total_pages = None

                while page_num <= max_pages:
                    if nav_count > 0:
                        time.sleep(delay)

                    url = f'https://wellfound.com{path}'
                    if page_num > 1:
                        url += f'?page={page_num}'

                    logger.info("Wellfound: navigating to %s", url)
                    nav_count += 1

                    try:
                        page.goto(url, wait_until='domcontentloaded', timeout=30000)
                        try:
                            page.wait_for_load_state('networkidle', timeout=10000)
                        except Exception:
                            pass
                        html = page.content()

                        if total_pages is None:
                            total_pages = min(_get_page_count(html), max_pages)
                            logger.info("Wellfound: %s has %d pages (capped at %d)",
                                        path, _get_page_count(html), total_pages)

                        jobs = _extract_from_next_data(html)
                        if not jobs:
                            jobs = _extract_from_html(html) or []

                        new_on_page = 0
                        for job in jobs:
                            apply_url = job.get('apply_url', '')
                            if apply_url and apply_url not in seen_urls:
                                seen_urls.add(apply_url)
                                all_jobs.append(job)
                                new_on_page += 1

                        logger.info("Wellfound: %d jobs from %s (page %d/%d, +%d new)",
                                    len(jobs), path, page_num, total_pages, new_on_page)

                        if new_on_page == 0:
                            break

                    except Exception as e:
                        logger.error("Wellfound: error on %s: %s", url, e)
                        break

                    page_num += 1
                    if page_num > total_pages:
                        break

        finally:
            page.close()

    logger.info("Wellfound CDP discovery: %d unique jobs found (%d navigations)", len(all_jobs), nav_count)
    return all_jobs


def normalize_for_raw_jobs(jobs: List[Dict], run_id: str) -> List[Dict]:
    """Transform wellfound job dicts to match the raw_jobs table schema."""
    normalized = []
    for job in jobs:
        raw_payload = job.get('raw_payload', {})
        normalized.append({
            'source': 'wellfound',
            'title': job.get('title', ''),
            'apply_url': job.get('apply_url', ''),
            'description_snippet': job.get('description_snippet', ''),
            'company_token': 'wellfound',
            'external_id': str(raw_payload.get('id', '')) if raw_payload else '',
            'raw_payload': raw_payload,
            'department': job.get('department', ''),
            'posted_at': job.get('posted_at'),
            'employment_type': job.get('employment_type', ''),
            'is_remote': job.get('is_remote', False),
        })
    return normalized

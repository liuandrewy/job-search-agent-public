"""Method 1: Detect ATS from careers URL redirects.

Fetches the company's careers URL and checks if it redirects to a
known ATS platform. Paired with html_miner (Method 3) — one fetch
feeds both analyses.
"""

import logging
from typing import Dict, Optional, Tuple

import requests

from src.utils.token_extractor import extract_token

logger = logging.getLogger(__name__)

_TIMEOUT = 10


def fetch_careers_page(
    careers_url: str,
    session: Optional[requests.Session] = None,
) -> Tuple[Optional[str], Optional[str]]:
    """Fetch a careers page and return (final_url, html_body).

    Args:
        careers_url: URL to fetch
        session: Optional requests.Session for connection pooling

    Returns:
        Tuple of (final_url after redirects, HTML body), or (None, None) on error
    """
    if not careers_url:
        return None, None

    sess = session or requests.Session()

    try:
        resp = sess.get(
            careers_url,
            timeout=_TIMEOUT,
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'},
            allow_redirects=True,
        )
        if resp.status_code != 200:
            logger.debug(f"Careers URL returned {resp.status_code}: {careers_url}")
            return None, None

        return resp.url, resp.text
    except requests.RequestException as e:
        logger.debug(f"Failed to fetch careers URL {careers_url}: {e}")
        return None, None


def detect_ats_from_redirect(
    careers_url: str,
    session: Optional[requests.Session] = None,
) -> Tuple[Optional[Dict], Optional[str]]:
    """Detect ATS from careers URL redirect chain.

    Fetches the URL, follows redirects, checks if the final URL
    matches a known ATS pattern. Also returns the HTML for further
    analysis by html_miner.

    Args:
        careers_url: Company's careers page URL
        session: Optional requests.Session

    Returns:
        Tuple of (token_info dict or None, HTML body or None)
    """
    final_url, html = fetch_careers_page(careers_url, session)
    if not final_url:
        return None, None

    token_info = extract_token(final_url)
    if token_info:
        logger.info(f"Careers URL redirect detected ATS: {careers_url} -> {token_info}")

    return token_info, html

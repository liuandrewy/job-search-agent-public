"""Method 4: Mine existing raw_jobs apply URLs for ATS detection.

Follows redirect chains from apply URLs to detect ATS providers.
Low cost — only HEAD requests to URLs we already have.
"""

import logging
from typing import Dict, List, Optional

import requests

from src.utils.token_extractor import extract_token

logger = logging.getLogger(__name__)

_TIMEOUT = 5
_MAX_URLS_PER_COMPANY = 5


def detect_ats_from_apply_urls(
    company_name: str,
    db,
    session: Optional[requests.Session] = None,
) -> Optional[Dict]:
    """Follow redirect chains from raw_jobs apply URLs to detect ATS.

    Queries raw_jobs for URLs matching the company name, then follows
    redirects on up to 5 URLs. If the final URL matches a known ATS
    pattern, returns the provider/token.

    Args:
        company_name: Company name to search for
        db: SupabaseClient instance
        session: Optional requests.Session for connection pooling

    Returns:
        Dict with 'provider' and 'token', or None
    """
    if not company_name:
        return None

    sess = session or requests.Session()

    # Search raw_jobs for apply URLs that might belong to this company
    # Use ilike to match company name in the URL or title
    try:
        result = db.client.table('raw_jobs').select('apply_url').ilike(
            'title', f'%{company_name}%'
        ).limit(_MAX_URLS_PER_COMPANY).execute()
    except Exception as e:
        logger.debug(f"Failed to query raw_jobs for {company_name}: {e}")
        return None

    urls = [r['apply_url'] for r in result.data if r.get('apply_url')]
    if not urls:
        return None

    for url in urls:
        # First check if the URL itself is already an ATS URL
        token_info = extract_token(url)
        if token_info:
            return token_info

        # Follow redirects via HEAD
        try:
            resp = sess.head(url, allow_redirects=True, timeout=_TIMEOUT)
            final_url = resp.url
            token_info = extract_token(final_url)
            if token_info:
                logger.info(f"Redirect walker found ATS for {company_name}: {token_info}")
                return token_info
        except requests.RequestException:
            continue

    return None

"""Method 5: Probe subdomains for ATS redirects.

Sends HEAD requests to common job-related subdomains (jobs.{domain},
careers.{domain}, etc.) and checks if they redirect to a known ATS.
"""

import logging
from typing import Dict, List, Optional
from urllib.parse import urlparse

import requests

from src.utils.token_extractor import extract_token

logger = logging.getLogger(__name__)

_TIMEOUT = 5
_SUBDOMAIN_PREFIXES = ['jobs', 'careers', 'apply', 'hire']


def extract_base_domain(url: str) -> Optional[str]:
    """Extract the base domain from a URL.

    Strips subdomains like 'www', 'jobs', 'careers' to get the root.

    Args:
        url: URL or domain string

    Returns:
        Base domain (e.g. 'stripe.com'), or None
    """
    if not url:
        return None

    # Add scheme if missing
    if not url.startswith(('http://', 'https://')):
        url = f'https://{url}'

    parsed = urlparse(url)
    host = parsed.netloc.lower()

    if not host:
        return None

    # Strip common subdomains
    parts = host.split('.')
    if len(parts) > 2 and parts[0] in ('www', 'jobs', 'careers', 'apply', 'hire'):
        parts = parts[1:]

    return '.'.join(parts)


def detect_ats_from_subdomains(
    domain: str,
    session: Optional[requests.Session] = None,
) -> Optional[Dict]:
    """Probe common subdomains for ATS redirects.

    Sends HEAD requests to jobs.{domain}, careers.{domain}, etc.
    and checks if the redirect target matches a known ATS URL.

    Args:
        domain: Base domain (e.g. 'stripe.com')
        session: Optional requests.Session for connection pooling

    Returns:
        Dict with 'provider' and 'token', or None
    """
    if not domain:
        return None

    sess = session or requests.Session()

    for prefix in _SUBDOMAIN_PREFIXES:
        url = f'https://{prefix}.{domain}'
        try:
            resp = sess.head(
                url,
                allow_redirects=True,
                timeout=_TIMEOUT,
                headers={'User-Agent': 'Mozilla/5.0'},
            )
            final_url = resp.url
            token_info = extract_token(final_url)
            if token_info:
                logger.info(f"DNS prober found ATS via {url} -> {token_info}")
                return token_info
        except requests.RequestException:
            continue

    return None


def detect_ats_from_company(
    company: Dict,
    session: Optional[requests.Session] = None,
) -> Optional[Dict]:
    """Probe subdomains for a company using its domain or careers_url.

    Args:
        company: Company dict with optional 'domain' and 'careers_url' keys
        session: Optional requests.Session

    Returns:
        Dict with 'provider' and 'token', or None
    """
    # Try explicit domain first
    domain = company.get('domain')
    if not domain:
        # Extract from careers_url
        domain = extract_base_domain(company.get('careers_url', ''))

    if not domain:
        return None

    return detect_ats_from_subdomains(domain, session)

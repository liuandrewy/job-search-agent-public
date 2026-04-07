"""URL normalization utilities.

Normalizes job URLs by stripping tracking parameters and standardizing format.
"""

import re
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

# Parameters to strip from URLs (tracking/referral params)
PARAMS_TO_STRIP = {
    'utm_source',
    'utm_medium',
    'utm_campaign',
    'utm_term',
    'utm_content',
    'gh_jid',
    'ref',
    'source',
    'lever-source',
    'lever-origin',
    'ashby_jid',
    'fbclid',
    'gclid',
    'mc_cid',
    'mc_eid',
}


def normalize_url(url: str) -> str:
    """
    Normalize a URL by stripping tracking params and standardizing format.

    - Converts http to https
    - Removes tracking parameters (utm_*, gh_jid, ref, source, etc.)
    - Preserves path and non-tracking query params
    - Removes trailing slashes from path
    - Lowercases the scheme and netloc

    Args:
        url: The URL to normalize

    Returns:
        Normalized URL string

    Examples:
        >>> normalize_url('http://jobs.lever.co/stripe/abc?lever-source=linkedin')
        'https://jobs.lever.co/stripe/abc'

        >>> normalize_url('https://boards.greenhouse.io/acme/jobs/123?gh_jid=456&utm_source=google')
        'https://boards.greenhouse.io/acme/jobs/123'
    """
    if not url:
        return url

    # Parse the URL
    parsed = urlparse(url)

    # Normalize scheme to https
    scheme = 'https'

    # Lowercase and de-www the netloc (domain)
    netloc = parsed.netloc.lower().removeprefix('www.')

    # Clean up the path (remove trailing slash unless it's just '/')
    path = parsed.path
    if path and path != '/' and path.endswith('/'):
        path = path.rstrip('/')

    # ATS-specific canonicalization to stabilize identity across source variants
    token_info = _safe_extract_token(url)
    path = _canonicalize_ats_path(netloc, path, token_info)
    netloc = _canonicalize_ats_host(netloc, token_info, path)

    # Filter out tracking parameters
    if parsed.query:
        params = parse_qs(parsed.query, keep_blank_values=True)
        filtered_params = {
            k: v for k, v in params.items()
            if k.lower() not in PARAMS_TO_STRIP
        }
        # Re-encode remaining params (use first value for each key)
        query = urlencode({k: v[0] for k, v in filtered_params.items()})
    else:
        query = ''

    # Reconstruct the URL
    normalized = urlunparse((
        scheme,
        netloc,
        path,
        '',  # params (rarely used)
        query,
        ''   # fragment (remove anchors)
    ))

    return normalized


def _safe_extract_token(url: str):
    """Best-effort ATS token extraction without hard dependency failures."""
    try:
        from .token_extractor import extract_token
        return extract_token(url)
    except Exception:
        return None


def _canonicalize_ats_host(netloc: str, token_info, path: str) -> str:
    """Canonicalize ATS host aliases."""
    host = netloc
    if host in {'job-boards.greenhouse.io', 'job-boards.eu.greenhouse.io'}:
        host = 'boards.greenhouse.io'

    provider = (token_info or {}).get('provider')
    if provider == 'greenhouse' and host in {
        'careersatdoordash.com',
        'careers.doordash.com',
        'careers.airbnb.com',
    }:
        if re.search(r'/[a-z0-9_-]+/jobs/\d+$', path):
            host = 'boards.greenhouse.io'

    return host


def _canonicalize_ats_path(netloc: str, path: str, token_info) -> str:
    """Canonicalize ATS URL paths into stable forms."""
    if not path:
        return path

    host = netloc
    canonical_path = path

    # Ashby and Lever tokens/ids can arrive with inconsistent case across sources.
    # These providers are case-insensitive for identity, so normalize path casing.
    if host in {'jobs.ashbyhq.com', 'jobs.lever.co'}:
        canonical_path = canonical_path.lower()

    provider = (token_info or {}).get('provider')
    token = (token_info or {}).get('token')
    if provider == 'greenhouse' and token:
        token_lc = str(token).lower()
        path_lc = canonical_path.lower()

        # Standard board paths (boards.greenhouse.io / job-boards.greenhouse.io)
        match = re.search(r'/jobs/(\d+)$', path_lc)
        if match:
            return f'/{token_lc}/jobs/{match.group(1)}'

        # Airbnb custom format
        match = re.search(r'/positions/(\d+)$', path_lc)
        if match:
            return f'/{token_lc}/jobs/{match.group(1)}'

        # DoorDash custom format: /jobs/<slug>/<id>
        match = re.search(r'/jobs/[^/]+/(\d+)$', path_lc)
        if match:
            return f'/{token_lc}/jobs/{match.group(1)}'

    return canonical_path


def extract_domain(url: str) -> str:
    """
    Extract the domain from a URL.

    Args:
        url: The URL to parse

    Returns:
        The domain (netloc) portion of the URL

    Examples:
        >>> extract_domain('https://boards.greenhouse.io/acme/jobs/123')
        'boards.greenhouse.io'
    """
    parsed = urlparse(url)
    return parsed.netloc.lower().removeprefix('www.')


def is_ats_url(url: str) -> bool:
    """
    Check if a URL is from a known ATS platform.

    Args:
        url: The URL to check

    Returns:
        True if URL is from Greenhouse, Lever, or Ashby

    Examples:
        >>> is_ats_url('https://boards.greenhouse.io/acme/jobs/123')
        True
        >>> is_ats_url('https://acme.com/careers')
        False
    """
    domain = extract_domain(url)
    ats_domains = {
        'boards.greenhouse.io',
        'job-boards.greenhouse.io',
        'job-boards.eu.greenhouse.io',
        'jobs.lever.co',
        'jobs.ashbyhq.com'
    }
    return domain in ats_domains

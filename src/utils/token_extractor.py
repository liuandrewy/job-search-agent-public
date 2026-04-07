"""Token extraction utilities.

Extracts ATS provider and company tokens from job URLs.
"""

import re
import logging
from typing import Dict, Optional, List, Tuple
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

# Custom career site domains mapped to their underlying ATS provider and board token.
# Checked before regex patterns so that branded domains (e.g. careersatdoordash.com)
# resolve to the correct ATS without needing a regex match on the hostname.
CUSTOM_DOMAIN_MAP = {
    'careersatdoordash.com': {'provider': 'greenhouse', 'token': 'doordashusa'},
    'careers.doordash.com':  {'provider': 'greenhouse', 'token': 'doordashusa'},
    'careers.airbnb.com':    {'provider': 'greenhouse', 'token': 'airbnb'},
}

# Regex patterns for extracting tokens from ATS URLs
ATS_PATTERNS = {
    'greenhouse': [
        # boards.greenhouse.io/{token}/jobs/{job_id}
        re.compile(r'^boards\.greenhouse\.io/([a-zA-Z][\w-]+)(?:/|$)'),
        # job-boards.greenhouse.io/{token}/jobs/{job_id}
        re.compile(r'^job-boards\.greenhouse\.io/([a-zA-Z][\w-]+)(?:/|$)'),
        # job-boards.eu.greenhouse.io/{token}/jobs/{job_id}
        re.compile(r'^job-boards\.eu\.greenhouse\.io/([a-zA-Z][\w-]+)(?:/|$)'),
    ],
    'lever': [
        # jobs.lever.co/{token}/{job_id}
        re.compile(r'^jobs\.lever\.co/([a-zA-Z][\w-]+)(?:/|$)'),
    ],
    'ashby': [
        # jobs.ashbyhq.com/{token}
        re.compile(r'^jobs\.ashbyhq\.com/([a-zA-Z][\w-]+)(?:/|$)'),
    ],
    'smartrecruiters': [
        # careers.smartrecruiters.com/{token}/{job_id}
        re.compile(r'^careers\.smartrecruiters\.com/([a-zA-Z][\w-]+)(?:/|$)'),
    ],
    'workday': [
        # {token}.wd1.myworkdayjobs.com/...
        re.compile(r'^([a-zA-Z][\w-]*)\.wd\d+\.myworkdayjobs\.com'),
    ],
    'workable': [
        # apply.workable.com/{token}/...
        re.compile(r'^apply\.workable\.com/([a-zA-Z][\w-]+)(?:/|$)'),
    ],
    'gem': [
        # jobs.gem.com/{token}/...
        re.compile(r'^jobs\.gem\.com/([a-zA-Z][\w-]+)(?:/|$)'),
    ],
    'recruitee': [
        # {token}.recruitee.com/...
        re.compile(r'^([a-zA-Z][\w-]+)\.recruitee\.com(?:/|$)'),
    ],
    'pinpoint': [
        # {token}.pinpointhq.com/...
        re.compile(r'^([a-zA-Z][\w-]+)\.pinpointhq\.com(?:/|$)'),
    ],
}


def extract_token(url: str) -> Optional[Dict[str, str]]:
    """
    Extract ATS provider and company token from a job URL.

    Args:
        url: The job URL to parse

    Returns:
        Dict with 'provider' and 'token' keys, or None if not an ATS URL
        or if the token appears to be invalid (e.g., numeric only)

    Examples:
        >>> extract_token('https://boards.greenhouse.io/stripe/jobs/123')
        {'provider': 'greenhouse', 'token': 'stripe'}

        >>> extract_token('https://jobs.lever.co/netflix/abc123')
        {'provider': 'lever', 'token': 'netflix'}

        >>> extract_token('https://jobs.ashbyhq.com/notion')
        {'provider': 'ashby', 'token': 'notion'}

        >>> extract_token('https://acme.com/careers')
        None
    """
    if not url:
        return None

    # Parse the URL
    parsed = urlparse(url)
    hostname = parsed.netloc.lower().removeprefix('www.')

    # Check custom domain map first (branded career sites backed by known ATS)
    if hostname in CUSTOM_DOMAIN_MAP:
        return dict(CUSTOM_DOMAIN_MAP[hostname])

    host_and_path = f"{parsed.netloc.lower()}{parsed.path}"

    # Try each provider's patterns
    for provider, patterns in ATS_PATTERNS.items():
        for pattern in patterns:
            match = pattern.match(host_and_path)
            if match:
                token = match.group(1)

                # Skip numeric-only tokens (these are job IDs, not company tokens)
                if token.isdigit():
                    logger.debug(f"Skipping numeric token: {token}")
                    return None

                # Skip very short tokens (likely not valid)
                if len(token) < 2:
                    logger.debug(f"Skipping short token: {token}")
                    return None

                return {
                    'provider': provider,
                    'token': token
                }

    return None


def extract_and_save_new_tokens(
    jobs: List[Dict],
    supabase_client
) -> Tuple[int, List[Dict]]:
    """
    Extract company tokens from job URLs and save new companies.

    For each job URL, extracts the ATS token and checks if a company
    with that provider/token combination exists. If not, creates a
    new company record.

    Args:
        jobs: List of job dicts with 'apply_url' key
        supabase_client: SupabaseClient instance for database operations

    Returns:
        Tuple of (count of new companies created, list of new company records)

    Example:
        >>> client = SupabaseClient()
        >>> jobs = [{'apply_url': 'https://boards.greenhouse.io/newco/jobs/1'}]
        >>> count, companies = extract_and_save_new_tokens(jobs, client)
        >>> print(f"Created {count} new companies")
    """
    seen_tokens = set()
    new_companies = []

    # Get existing companies for dedup
    existing = supabase_client.get_active_companies()
    existing_keys = {
        (c['ats_provider'], c['ats_token'])
        for c in existing
    }

    for job in jobs:
        url = job.get('apply_url', '')
        token_info = extract_token(url)

        if not token_info:
            continue

        key = (token_info['provider'], token_info['token'])

        # Skip if already exists or already seen in this batch
        if key in existing_keys or key in seen_tokens:
            continue

        seen_tokens.add(key)

        # Create new company record
        # Use token as name initially (can be updated later)
        company_data = {
            'name': token_info['token'].replace('-', ' ').title(),
            'ats_provider': token_info['provider'],
            'ats_token': token_info['token'],
            'is_active': True
        }

        try:
            result = supabase_client.upsert_company(company_data)
            new_companies.append(result)
            logger.info(f"Created new company: {company_data['name']} ({key})")
        except Exception as e:
            logger.warning(f"Failed to create company for {key}: {e}")

    return len(new_companies), new_companies


def get_company_from_url(url: str, companies: List[Dict]) -> Optional[Dict]:
    """
    Find the company record matching a job URL.

    Args:
        url: Job URL to match
        companies: List of company dicts to search

    Returns:
        Matching company dict or None
    """
    token_info = extract_token(url)
    if not token_info:
        return None

    for company in companies:
        if (company.get('ats_provider') == token_info['provider'] and
                company.get('ats_token') == token_info['token']):
            return company

    return None

"""Method 3: Parse HTML for ATS embeds, iframes, and scripts.

Analyzes the HTML body of a careers page (already fetched by careers_url.py)
to detect embedded ATS widgets. No additional HTTP requests.
"""

import re
import logging
from typing import Dict, Optional

from src.utils.token_extractor import extract_token

logger = logging.getLogger(__name__)

# Patterns for ATS embeds in HTML
_GREENHOUSE_EMBED = re.compile(
    r'(?:src|href)\s*=\s*["\']'
    r'(https?://boards\.greenhouse\.io/[a-zA-Z][\w-]+[^"\']*)["\']',
    re.IGNORECASE,
)

_LEVER_EMBED = re.compile(
    r'(?:src|href)\s*=\s*["\']'
    r'(https?://jobs\.lever\.co/[a-zA-Z][\w-]+[^"\']*)["\']',
    re.IGNORECASE,
)

_ASHBY_EMBED = re.compile(
    r'(?:src|href)\s*=\s*["\']'
    r'(https?://jobs\.ashbyhq\.com/[a-zA-Z][\w-]+[^"\']*)["\']',
    re.IGNORECASE,
)

_SMARTRECRUITERS_EMBED = re.compile(
    r'(?:src|href)\s*=\s*["\']'
    r'(https?://careers\.smartrecruiters\.com/[a-zA-Z][\w-]+[^"\']*)["\']',
    re.IGNORECASE,
)

_WORKDAY_EMBED = re.compile(
    r'(?:src|href)\s*=\s*["\']'
    r'(https?://[a-zA-Z][\w-]*\.wd\d+\.myworkdayjobs\.com[^"\']*)["\']',
    re.IGNORECASE,
)

# Greenhouse script embed pattern
_GREENHOUSE_SCRIPT = re.compile(
    r'<script\b[^>]*src\s*=\s*["\']'
    r'https?://boards\.greenhouse\.io/embed/job_board/js\?for=([a-zA-Z][\w-]+)'
    r'["\']',
    re.IGNORECASE,
)

_ATS_PATTERNS = [
    _GREENHOUSE_EMBED,
    _GREENHOUSE_SCRIPT,
    _LEVER_EMBED,
    _ASHBY_EMBED,
    _SMARTRECRUITERS_EMBED,
    _WORKDAY_EMBED,
]


def detect_ats_from_html(html: str) -> Optional[Dict]:
    """Parse HTML to find embedded ATS widgets.

    Searches for known patterns: iframe src, script src, anchor href
    pointing to Greenhouse, Lever, Ashby, SmartRecruiters, or Workday.

    Args:
        html: Raw HTML string of the careers page

    Returns:
        Dict with 'provider' and 'token', or None
    """
    if not html:
        return None

    # Try each pattern
    for pattern in _ATS_PATTERNS:
        match = pattern.search(html)
        if match:
            url_or_token = match.group(1)

            # Greenhouse script embed returns token directly
            if pattern is _GREENHOUSE_SCRIPT:
                logger.info(f"HTML miner found Greenhouse script embed: {url_or_token}")
                return {'provider': 'greenhouse', 'token': url_or_token}

            # Other patterns return URLs — extract token
            token_info = extract_token(url_or_token)
            if token_info:
                logger.info(f"HTML miner found ATS embed: {token_info}")
                return token_info

    return None

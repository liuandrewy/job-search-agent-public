"""Cookie management for authenticated Indeed scraping.

Uses the shared CookieManager base class with Indeed-specific validation.
Indeed uses Cloudflare for bot protection — the cf_clearance cookie is critical.
"""

from typing import Dict

import requests

from ..utils.cookie_manager import CookieManager
from ..utils.logging_config import get_logger

logger = get_logger(__name__)

COOKIE_FILE = '.indeed-cookies.json'
VALIDATION_URL = 'https://www.indeed.com/jobs?q=strategy+operations&l=Austin%2C+TX'
VALIDATION_TIMEOUT = 15

# Browser-like headers for Indeed requests
REQUEST_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
        'AppleWebKit/537.36 (KHTML, like Gecko) '
        'Chrome/120.0.0.0 Safari/537.36'
    ),
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
    'Accept-Encoding': 'gzip, deflate, br',
    'Connection': 'keep-alive',
    'Upgrade-Insecure-Requests': '1',
    'Sec-Fetch-Dest': 'document',
    'Sec-Fetch-Mode': 'navigate',
    'Sec-Fetch-Site': 'none',
    'Sec-Fetch-User': '?1',
}

# Markers that indicate a valid Indeed search results page
VALID_PAGE_MARKERS = ['data-jk', 'jobsearch-ResultsList', 'job_seen_beacon']

# Markers that indicate bot detection / blocking
BLOCK_MARKERS = ['unusual traffic', 'verify you are human', 'please verify', 'captcha']


class IndeedCookieManager(CookieManager):
    """Indeed-specific cookie manager."""

    source_name = 'indeed'
    cookie_file = COOKIE_FILE
    env_var = 'INDEED_COOKIES_JSON'
    validation_url = VALIDATION_URL

    def validate_cookies(self, cookies: Dict[str, str]) -> bool:
        """Check if cookies produce a valid Indeed search results page.

        Looks for job card HTML markers and checks for bot detection pages.
        """
        try:
            response = requests.get(
                VALIDATION_URL,
                headers=REQUEST_HEADERS,
                cookies=cookies,
                timeout=VALIDATION_TIMEOUT,
            )

            if response.status_code != 200:
                logger.warning(f"Indeed cookie validation failed: status={response.status_code}")
                return False

            text = response.text
            text_lower = text.lower()

            # Check for blocking
            for marker in BLOCK_MARKERS:
                if marker in text_lower:
                    logger.warning(f"Indeed cookie validation: blocked ({marker})")
                    return False

            # Check for valid content
            for marker in VALID_PAGE_MARKERS:
                if marker in text:
                    logger.info("Indeed cookies are valid")
                    return True

            logger.warning("Indeed cookie validation failed: no job card markers found")
            return False

        except Exception as e:
            logger.warning(f"Indeed cookie validation error: {e}")
            return False

    def generate_chrome_prompt(self) -> str:
        """Generate instructions for extracting Indeed cookies from Chrome."""
        return """Extract Indeed session cookies for authenticated scraping.

Steps:
1. Navigate to https://www.indeed.com/jobs?q=strategy+operations&l=Austin%2C+TX
2. Wait for the page to fully load (look for job listing cards)
3. No login is needed — just browse the search results
4. Open DevTools (F12) -> Application tab -> Cookies -> www.indeed.com
5. Format ALL cookies as a JSON object where keys are cookie names and values are cookie values:
   {"cookie_name_1": "cookie_value_1", "cookie_name_2": "cookie_value_2", ...}
6. Print ONLY the JSON object, nothing else

Critical cookies to capture (include ALL cookies, not just these):
- cf_clearance (Cloudflare challenge clearance — most important)
- __cf_bm (Cloudflare bot management)
- JSESSIONID or equivalent session cookie
- indeed_rcc
- CTK
- Any other indeed.com cookies

Output the complete JSON object with all indeed.com cookies."""


# Singleton instance
_manager = IndeedCookieManager()


# Module-level convenience functions
def load_cookies():
    return _manager.load_cookies()


def save_cookies(cookies):
    _manager.save_cookies(cookies)


def validate_cookies(cookies):
    return _manager.validate_cookies(cookies)


def interactive_cookie_refresh():
    return _manager.interactive_refresh()


def generate_chrome_prompt():
    return _manager.generate_chrome_prompt()

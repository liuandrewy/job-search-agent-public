"""Cookie management for authenticated Wellfound scraping.

Handles loading, saving, validating, and refreshing session cookies
needed to bypass Wellfound's DataDome anti-bot protection.

Uses the shared CookieManager base class with Wellfound-specific validation.
"""

from typing import Optional, Dict

import requests

from ..utils.cookie_manager import CookieManager
from ..utils.logging_config import get_logger

logger = get_logger(__name__)

COOKIE_FILE = '.wellfound-cookies.json'
VALIDATION_URL = 'https://wellfound.com/role/l/strategy-operations/austin'
VALIDATION_TIMEOUT = 15


class WellfoundCookieManager(CookieManager):
    """Wellfound-specific cookie manager."""

    source_name = 'wellfound'
    cookie_file = COOKIE_FILE
    env_var = 'WELLFOUND_COOKIES_JSON'
    validation_url = VALIDATION_URL

    def validate_cookies(self, cookies: Optional[Dict[str, str]] = None) -> bool:
        """Check if Wellfound is accessible via CDP (Chrome DevTools Protocol).

        Connects to the user's real Chrome browser and navigates to a
        Wellfound search page. If __NEXT_DATA__ is present, cookies are valid.
        The cookies arg is ignored — we use Chrome's built-in session.
        """
        try:
            from playwright.sync_api import sync_playwright
            from ..utils.chrome_cdp import ensure_chrome_cdp

            cdp_url = ensure_chrome_cdp()

            with sync_playwright() as p:
                browser = p.chromium.connect_over_cdp(cdp_url)
                context = browser.contexts[0]
                page = context.new_page()
                try:
                    page.goto(VALIDATION_URL, wait_until='networkidle', timeout=20000)
                    html = page.content()
                finally:
                    page.close()

            if '__NEXT_DATA__' in html:
                logger.info("Wellfound session valid (via Chrome CDP)")
                return True

            logger.warning("Wellfound validation failed: no __NEXT_DATA__ in page")
            return False

        except Exception as e:
            logger.warning(f"Wellfound validation error: {e}")
            return False

    def generate_chrome_prompt(self) -> str:
        """Generate a prompt for Claude for Chrome to extract Wellfound cookies."""
        return """Extract Wellfound session cookies for authenticated scraping.

Steps:
1. Navigate to https://wellfound.com/role/l/strategy-operations/austin
2. Wait for the page to fully load (look for job listings)
3. If prompted to log in, complete the login flow first
4. Once on the search results page, extract ALL cookies for the wellfound.com domain
5. Format the cookies as a JSON object where keys are cookie names and values are cookie values:
   {"cookie_name_1": "cookie_value_1", "cookie_name_2": "cookie_value_2", ...}
6. Print ONLY the JSON object, nothing else

Important cookies to look for (include ALL cookies, not just these):
- _wellfound_session
- datadome
- __cf_bm
- _ga (and related analytics cookies)

Output the complete JSON object with all wellfound.com cookies."""


# Singleton instance
_manager = WellfoundCookieManager()


# Module-level functions for backward compatibility
def load_cookies() -> Optional[Dict[str, str]]:
    """Load Wellfound session cookies from file or environment variable."""
    return _manager.load_cookies()


def save_cookies(cookies: Dict[str, str]) -> None:
    """Save cookies to .wellfound-cookies.json at project root."""
    _manager.save_cookies(cookies)


def validate_cookies(cookies: Dict[str, str]) -> bool:
    """Check if cookies are valid by making a test request to Wellfound."""
    return _manager.validate_cookies(cookies)


def interactive_cookie_refresh() -> Optional[Dict[str, str]]:
    """Prompt user to manually refresh Wellfound cookies."""
    return _manager.interactive_refresh()


def generate_chrome_prompt() -> str:
    """Generate a prompt for Claude for Chrome to extract Wellfound cookies."""
    return _manager.generate_chrome_prompt()

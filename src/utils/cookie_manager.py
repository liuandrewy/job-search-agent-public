"""Generic cookie manager base class for authenticated scraping.

Provides a reusable 3-tier cookie loading pattern (env var -> DB -> file),
validation, saving, and interactive refresh. Subclasses implement site-specific
validation and extraction instructions.
"""

import json
import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional, Dict

from .logging_config import get_logger

logger = get_logger(__name__)


class CookieManager(ABC):
    """Base class for site-specific cookie management.

    Subclasses must implement:
        - validate_cookies(cookies) -> bool
        - generate_chrome_prompt() -> str

    And set class attributes:
        - source_name: str (e.g. 'wellfound', 'indeed')
        - cookie_file: str (e.g. '.wellfound-cookies.json')
        - env_var: str (e.g. 'WELLFOUND_COOKIES_JSON')
        - validation_url: str
    """

    source_name: str = ''
    cookie_file: str = ''
    env_var: str = ''
    validation_url: str = ''

    def load_cookies(self) -> Optional[Dict[str, str]]:
        """Load cookies with 3-tier fallback: env var -> DB -> local file.

        Returns:
            Dict of {cookie_name: cookie_value} or None if not found.
        """
        # 1. Environment variable
        env_json = os.environ.get(self.env_var)
        if env_json:
            try:
                cookies = json.loads(env_json)
                if isinstance(cookies, dict) and cookies:
                    logger.info(f"Loaded {self.source_name} cookies from {self.env_var} env var")
                    return cookies
            except (json.JSONDecodeError, TypeError) as e:
                logger.warning(f"Failed to parse {self.env_var} env var: {e}")

        # 2. source_parameters DB table
        try:
            from .source_parameters import get_param
            db_cookies = get_param(self.source_name, 'cookies_json', default=None)
            if isinstance(db_cookies, dict) and db_cookies:
                logger.info(f"Loaded {self.source_name} cookies from source_parameters table")
                return db_cookies
        except Exception:
            pass

        # 3. Local file
        cookie_path = Path(self.cookie_file)
        if cookie_path.exists():
            try:
                with open(cookie_path, 'r') as f:
                    cookies = json.load(f)
                if isinstance(cookies, dict) and cookies:
                    logger.info(f"Loaded {self.source_name} cookies from {self.cookie_file}")
                    return cookies
            except (json.JSONDecodeError, IOError) as e:
                logger.warning(f"Failed to read {self.cookie_file}: {e}")

        logger.info(f"No {self.source_name} cookies found")
        return None

    def save_cookies(self, cookies: Dict[str, str]) -> None:
        """Save cookies to local JSON file.

        Args:
            cookies: Dict of {cookie_name: cookie_value}
        """
        cookie_path = Path(self.cookie_file)
        with open(cookie_path, 'w') as f:
            json.dump(cookies, f, indent=2)
        logger.info(f"Saved {self.source_name} cookies to {self.cookie_file}")

    @abstractmethod
    def validate_cookies(self, cookies: Dict[str, str]) -> bool:
        """Check if cookies produce a valid authenticated response.

        Args:
            cookies: Dict of {cookie_name: cookie_value}

        Returns:
            True if cookies are valid.
        """

    @abstractmethod
    def generate_chrome_prompt(self) -> str:
        """Generate instructions for extracting cookies from Chrome DevTools.

        Returns:
            A self-contained prompt string.
        """

    def interactive_refresh(self) -> Optional[Dict[str, str]]:
        """Prompt user to manually refresh cookies.

        Prints extraction instructions and accepts JSON paste from stdin.

        Returns:
            Dict of {cookie_name: cookie_value} or None if aborted/failed.
        """
        print(f"\n{'=' * 60}")
        print(f"{self.source_name.capitalize()} cookies expired. Refresh required (~60 seconds).")
        print('=' * 60)
        print()
        print("1. Open Chrome and navigate to:")
        print(f"   {self.validation_url}")
        print("2. Log in if prompted")
        print("3. Open DevTools (F12) -> Application tab -> Cookies -> domain")
        print("4. Copy ALL cookie name=value pairs (or export as JSON)")
        print('5. Paste the JSON below (or type "skip" to abort):')
        print()

        try:
            user_input = input("Paste cookie JSON> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nAborted.")
            return None

        if not user_input or user_input.lower() == 'skip':
            print("Skipped cookie refresh.")
            return None

        try:
            cookies = json.loads(user_input)
            if not isinstance(cookies, dict) or not cookies:
                print('Error: Expected a non-empty JSON object {"name": "value", ...}')
                return None

            print("Validating pasted cookies...")
            if self.validate_cookies(cookies):
                self.save_cookies(cookies)
                print("Cookies saved and validated successfully!")
                return cookies
            else:
                print("Error: Pasted cookies failed validation.")
                return None

        except json.JSONDecodeError as e:
            print(f"Error: Invalid JSON — {e}")
            return None

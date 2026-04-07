"""Smoke tests for Wellfound discovery (require network)."""

import pytest
import requests

from src.discovery.wellfound import (
    _fetch_search_page,
    REQUEST_HEADERS,
    WellfoundBlockedError,
)


@pytest.mark.smoke
class TestWellfoundSmoke:
    def test_fetch_wellfound_page(self):
        """Verify we can at least reach wellfound.com (may get 403)."""
        session = requests.Session()
        session.headers.update(REQUEST_HEADERS)

        url = 'https://wellfound.com/role/l/strategy-operations/austin'

        try:
            jobs = _fetch_search_page(session, url)
            # If we got through, we should get a list (possibly empty)
            assert isinstance(jobs, list)
        except WellfoundBlockedError:
            # 403 is expected behavior with DataDome protection
            pytest.skip("Wellfound blocked request (403 - DataDome anti-bot)")

    def test_wellfound_homepage_reachable(self):
        """Verify wellfound.com is reachable at all."""
        session = requests.Session()
        session.headers.update(REQUEST_HEADERS)

        response = session.get('https://wellfound.com', timeout=15)
        # Should get some response (200, 403, or redirect)
        assert response.status_code in (200, 301, 302, 403)

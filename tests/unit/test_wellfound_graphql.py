"""Unit tests for Wellfound authenticated scraper modules.

Tests wellfound_cookies.py and wellfound_graphql.py using mocks —
no real HTTP requests or database calls.
"""

import json
import os
from unittest import mock
from unittest.mock import MagicMock, patch, mock_open

import pytest


# ── Sample data ──────────────────────────────────────────────────────

SAMPLE_APOLLO_JOB = {
    'source': 'wellfound',
    'source_identifier': 'wellfound',
    'title': 'Strategy & Operations Manager',
    'company_name': 'TechStartup Inc',
    'location': 'Austin, TX',
    'apply_url': 'https://wellfound.com/company/techstartup/jobs/12345',
    'description_html': '',
    'description_snippet': 'Join our team to drive strategic initiatives...',
    'department': '',
    'posted_at': '2026-02-01T00:00:00Z',
    'salary_min': 120000,
    'salary_max': 160000,
    'salary_currency': 'USD',
    'salary_text': '$120K - $160K',
    'is_remote': False,
    'raw_payload': {
        'id': '12345',
        'title': 'Strategy & Operations Manager',
        '_wellfound_equity': '0.5% - 1.0%',
        '_wellfound_company_stage': 'Series A',
    }
}

SAMPLE_COOKIES = {
    '_wellfound_session': 'abc123',
    'datadome': 'xyz789',
    '__cf_bm': 'cftoken',
}

HTML_WITH_NEXT_DATA = '''
<html><body>
<script id="__NEXT_DATA__" type="application/json">
{"props":{"pageProps":{"apolloState":{"data":{}}}}}
</script>
</body></html>
'''

HTML_WITHOUT_NEXT_DATA = '<html><body><h1>Blocked</h1></body></html>'


# ── Test: normalize_for_raw_jobs ─────────────────────────────────────

class TestNormalizeForRawJobs:

    def test_normalize_for_raw_jobs(self):
        """Verify output matches raw_jobs schema with correct field mapping."""
        from src.discovery.wellfound_graphql import normalize_for_raw_jobs

        result = normalize_for_raw_jobs([SAMPLE_APOLLO_JOB], 'run-001')

        assert len(result) == 1
        r = result[0]
        assert r['source'] == 'wellfound'
        assert r['title'] == 'Strategy & Operations Manager'
        assert r['apply_url'] == 'https://wellfound.com/company/techstartup/jobs/12345'
        assert r['description_snippet'] == 'Join our team to drive strategic initiatives...'
        assert r['company_token'] == 'wellfound'
        assert r['external_id'] == '12345'
        assert r['raw_payload']['id'] == '12345'
        assert r['department'] == ''
        assert r['posted_at'] == '2026-02-01T00:00:00Z'
        assert r['is_remote'] is False

    def test_normalize_handles_missing_raw_payload(self):
        """Job with no raw_payload still normalizes without error."""
        from src.discovery.wellfound_graphql import normalize_for_raw_jobs

        job = {**SAMPLE_APOLLO_JOB, 'raw_payload': {}}
        result = normalize_for_raw_jobs([job], 'run-002')

        assert len(result) == 1
        assert result[0]['external_id'] == ''
        assert result[0]['raw_payload'] == {}


# ── Test: fetch_wellfound_authenticated ──────────────────────────────

class TestFetchAuthenticated:

    @patch('src.discovery.wellfound_graphql.fetch_single_page')
    @patch('src.discovery.wellfound_graphql.time')
    def test_fetch_handles_403_gracefully(self, mock_time, mock_fetch):
        """403 on both attempts logs warning and returns empty list."""
        from src.discovery.wellfound import WellfoundBlockedError
        from src.discovery.wellfound_graphql import fetch_wellfound_authenticated

        mock_fetch.side_effect = WellfoundBlockedError("403 Forbidden")

        result = fetch_wellfound_authenticated(
            SAMPLE_COOKIES,
            search_paths=['/role/l/test/austin'],
        )

        assert result == []

    @patch('src.discovery.wellfound_graphql.fetch_single_page')
    @patch('src.discovery.wellfound_graphql.time')
    def test_fetch_handles_empty_next_data(self, mock_time, mock_fetch):
        """Response with __NEXT_DATA__ but no jobs returns empty list."""
        from src.discovery.wellfound_graphql import fetch_wellfound_authenticated

        mock_fetch.return_value = []

        result = fetch_wellfound_authenticated(
            SAMPLE_COOKIES,
            search_paths=['/role/l/test/austin'],
        )

        assert result == []

    @patch('src.discovery.wellfound_graphql.fetch_single_page')
    @patch('src.discovery.wellfound_graphql.time')
    def test_fetch_deduplicates_by_url(self, mock_time, mock_fetch):
        """Jobs from different search paths with same apply_url are deduplicated."""
        from src.discovery.wellfound_graphql import fetch_wellfound_authenticated

        job1 = {**SAMPLE_APOLLO_JOB}
        job2 = {**SAMPLE_APOLLO_JOB, 'title': 'Same Job Different Path'}
        # Both have same apply_url

        mock_fetch.side_effect = [[job1], [job2]]

        result = fetch_wellfound_authenticated(
            SAMPLE_COOKIES,
            search_paths=['/path1', '/path2'],
        )

        assert len(result) == 1
        assert result[0]['title'] == 'Strategy & Operations Manager'


# ── Test: fetch_single_page ──────────────────────────────────────────

class TestFetchSinglePage:

    @patch('src.discovery.wellfound_graphql._extract_from_next_data')
    def test_fetch_single_page_403_raises(self, mock_extract):
        """403 response raises WellfoundBlockedError."""
        from src.discovery.wellfound import WellfoundBlockedError
        from src.discovery.wellfound_graphql import fetch_single_page

        mock_session = MagicMock()
        mock_response = MagicMock()
        mock_response.status_code = 403
        mock_session.get.return_value = mock_response

        with pytest.raises(WellfoundBlockedError):
            fetch_single_page(mock_session, 'https://wellfound.com/test')


# ── Test: Cookie loading ─────────────────────────────────────────────

class TestCookieLoad:

    @patch('src.utils.cookie_manager.Path')
    def test_cookie_load_from_file(self, mock_path_cls):
        """load_cookies reads and parses JSON from cookie file."""
        from src.discovery.wellfound_cookies import load_cookies

        mock_path_instance = MagicMock()
        mock_path_instance.exists.return_value = True
        mock_path_cls.return_value = mock_path_instance

        cookie_json = json.dumps(SAMPLE_COOKIES)

        with patch.dict(os.environ, {}, clear=False):
            # Ensure env var is not set
            os.environ.pop('WELLFOUND_COOKIES_JSON', None)
            with patch('src.utils.source_parameters.get_param', return_value=None):
                with patch('builtins.open', mock_open(read_data=cookie_json)):
                    result = load_cookies()

        assert result == SAMPLE_COOKIES

    def test_cookie_load_from_env(self):
        """load_cookies reads from WELLFOUND_COOKIES_JSON env var."""
        from src.discovery.wellfound_cookies import load_cookies

        cookie_json = json.dumps(SAMPLE_COOKIES)

        with patch.dict(os.environ, {'WELLFOUND_COOKIES_JSON': cookie_json}):
            result = load_cookies()

        assert result == SAMPLE_COOKIES

    @patch('src.utils.cookie_manager.Path')
    def test_cookie_load_returns_none_when_missing(self, mock_path_cls):
        """No file and no env var returns None."""
        from src.discovery.wellfound_cookies import load_cookies

        mock_path_instance = MagicMock()
        mock_path_instance.exists.return_value = False
        mock_path_cls.return_value = mock_path_instance

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('WELLFOUND_COOKIES_JSON', None)
            with patch('src.utils.source_parameters.get_param', return_value=None):
                result = load_cookies()

        assert result is None


# ── Test: Cookie validation ──────────────────────────────────────────

class TestCookieValidation:

    @patch('src.discovery.wellfound_cookies.requests.get')
    def test_validate_cookies_returns_true_on_200(self, mock_get):
        """200 response with __NEXT_DATA__ returns True."""
        from src.discovery.wellfound_cookies import validate_cookies

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = HTML_WITH_NEXT_DATA
        mock_get.return_value = mock_response

        assert validate_cookies(SAMPLE_COOKIES) is True

    @patch('src.discovery.wellfound_cookies.requests.get')
    def test_validate_cookies_returns_false_on_403(self, mock_get):
        """403 response returns False."""
        from src.discovery.wellfound_cookies import validate_cookies

        mock_response = MagicMock()
        mock_response.status_code = 403
        mock_response.text = HTML_WITHOUT_NEXT_DATA
        mock_get.return_value = mock_response

        assert validate_cookies(SAMPLE_COOKIES) is False


# ── Test: Chrome prompt ──────────────────────────────────────────────

class TestChromePrompt:

    def test_generate_chrome_prompt_returns_string(self):
        """generate_chrome_prompt returns a non-empty string with wellfound.com."""
        from src.discovery.wellfound_cookies import generate_chrome_prompt

        result = generate_chrome_prompt()
        assert isinstance(result, str)
        assert len(result) > 0
        assert 'wellfound.com' in result

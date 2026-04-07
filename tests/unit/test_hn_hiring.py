"""Tests for HN Who is Hiring discovery module."""

from unittest.mock import patch, MagicMock

from src.discovery.hn_hiring import fetch_jobs, parse_hn_comment, _find_latest_thread


SAMPLE_COMMENT_STANDARD = {
    'id': 99001,
    'text': 'Acme Corp | Senior Strategy Lead | San Francisco, CA | Remote OK | $180-220k',
    'by': 'acme_recruiter',
    'time': 1711929600,
}

SAMPLE_COMMENT_MINIMAL = {
    'id': 99002,
    'text': 'StartupXYZ | Operations Manager',
    'by': 'startup_founder',
    'time': 1711929600,
}

SAMPLE_COMMENT_UNPARSEABLE = {
    'id': 99003,
    'text': 'Looking for a new role in data science, based in NYC.',
    'by': 'jobseeker',
    'time': 1711929600,
}


class TestParseComment:
    def test_standard_format(self):
        result = parse_hn_comment(SAMPLE_COMMENT_STANDARD)
        assert result is not None
        assert result['company_name'] == 'Acme Corp'
        assert result['title'] == 'Senior Strategy Lead'
        assert result['location'] == 'San Francisco, CA'
        assert result['is_remote'] is True
        assert result['source'] == 'hn_who_is_hiring'

    def test_minimal_format(self):
        result = parse_hn_comment(SAMPLE_COMMENT_MINIMAL)
        assert result is not None
        assert result['company_name'] == 'StartupXYZ'
        assert result['title'] == 'Operations Manager'
        assert result['location'] == ''

    def test_unparseable_returns_none(self):
        result = parse_hn_comment(SAMPLE_COMMENT_UNPARSEABLE)
        assert result is None

    def test_empty_text_returns_none(self):
        assert parse_hn_comment({'text': '', 'id': 1}) is None


class TestFindLatestThread:
    @patch('src.discovery.hn_hiring.requests.get')
    def test_finds_thread(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            'hits': [{'objectID': '42000', 'title': 'Ask HN: Who is hiring? (April 2026)'}]
        }
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp
        assert _find_latest_thread() == '42000'

    @patch('src.discovery.hn_hiring.requests.get')
    def test_timeout_returns_none(self, mock_get):
        import requests
        mock_get.side_effect = requests.Timeout()
        assert _find_latest_thread() is None

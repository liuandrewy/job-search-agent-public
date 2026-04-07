"""Tests for The Muse discovery module."""

from unittest.mock import patch, MagicMock

from src.discovery.themuse import fetch_jobs, transform_muse_job


SAMPLE_RESULT = {
    'id': 1234,
    'name': 'Business Operations Manager',
    'company': {'id': 1, 'name': 'Acme Corp', 'short_name': 'acme'},
    'locations': [{'name': 'Austin, TX'}],
    'levels': [{'name': 'Senior Level', 'short_name': 'senior'}],
    'refs': {'landing_page': 'https://www.themuse.com/jobs/acme/biz-ops'},
    'publication_date': '2026-03-01',
    'categories': [{'name': 'Business Operations'}],
    'contents': '<p>Lead operations.</p>',
}

SAMPLE_REMOTE_RESULT = {
    'id': 5678,
    'name': 'Remote Strategy Lead',
    'company': {'id': 2, 'name': 'TestCo', 'short_name': 'testco'},
    'locations': [{'name': 'Flexible / Remote'}],
    'levels': [],
    'refs': {'landing_page': 'https://www.themuse.com/jobs/testco/strat'},
    'publication_date': '2026-03-15',
    'categories': [],
    'contents': '',
}


def _make_api_response(results, page=0, page_count=1):
    return {'results': results, 'page': page, 'page_count': page_count, 'total': len(results)}


class TestTransformJob:
    def test_basic_fields(self):
        result = transform_muse_job(SAMPLE_RESULT)
        assert result['source'] == 'themuse'
        assert result['title'] == 'Business Operations Manager'
        assert result['company_name'] == 'Acme Corp'
        assert result['company_token'] == 'acme'
        assert result['location'] == 'Austin, TX'
        assert result['is_remote'] is False

    def test_remote_detection(self):
        result = transform_muse_job(SAMPLE_REMOTE_RESULT)
        assert result['is_remote'] is True


class TestFetchJobs:
    @patch('src.discovery.themuse.requests.get')
    def test_single_page(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = _make_api_response([SAMPLE_RESULT])
        mock_get.return_value = mock_resp
        jobs = fetch_jobs(max_pages=1)
        assert len(jobs) == 1

    @patch('src.discovery.themuse.requests.get')
    def test_timeout_returns_empty(self, mock_get):
        import requests
        mock_get.side_effect = requests.Timeout()
        assert fetch_jobs(max_pages=1) == []

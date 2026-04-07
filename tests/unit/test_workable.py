"""Tests for Workable discovery module."""

from unittest.mock import patch, MagicMock

import pytest

from src.discovery.workable import fetch_jobs, fetch_jobs_for_companies, transform_workable_job


SAMPLE_POSTING = {
    'title': 'Strategy & Operations Manager',
    'shortcode': 'ABC123',
    'department': 'Operations',
    'employment_type': 'Full-time',
    'url': 'https://apply.workable.com/j/ABC123',
    'application_url': 'https://apply.workable.com/j/ABC123/apply',
    'shortlink': 'https://apply.workable.com/j/ABC123',
    'published_on': '2026-03-01',
    'city': 'Austin',
    'state': 'Texas',
    'country': 'US',
    'telecommuting': False,
}

SAMPLE_REMOTE_POSTING = {
    'title': 'Remote Ops Lead',
    'shortcode': 'DEF456',
    'department': 'Ops',
    'url': 'https://apply.workable.com/j/DEF456',
    'city': 'Remote',
    'country': 'US',
    'telecommuting': True,
}

SAMPLE_MINIMAL_POSTING = {
    'title': 'Analyst',
    'shortcode': 'GHI789',
}


class TestTransformJob:
    def test_basic_fields(self):
        result = transform_workable_job(SAMPLE_POSTING, 'acme', 'Acme Corp')
        assert result['source'] == 'workable_api'
        assert result['source_identifier'] == 'acme'
        assert result['title'] == 'Strategy & Operations Manager'
        assert result['company_name'] == 'Acme Corp'
        assert result['location'] == 'Austin, Texas, US'
        assert result['department'] == 'Operations'
        assert result['employment_type'] == 'Full-time'
        assert result['is_remote'] is False
        assert result['posted_at'] == '2026-03-01'
        assert result['description_html'] == ''
        assert result['description_snippet'] == ''

    def test_apply_url_prefers_application_url(self):
        result = transform_workable_job(SAMPLE_POSTING, 'acme')
        assert result['apply_url'] == 'https://apply.workable.com/j/ABC123/apply'

    def test_apply_url_falls_back_to_url(self):
        posting = {**SAMPLE_POSTING}
        del posting['application_url']
        result = transform_workable_job(posting, 'acme')
        assert result['apply_url'] == 'https://apply.workable.com/j/ABC123'

    def test_remote_detection(self):
        result = transform_workable_job(SAMPLE_REMOTE_POSTING, 'acme')
        assert result['is_remote'] is True

    def test_minimal_posting(self):
        result = transform_workable_job(SAMPLE_MINIMAL_POSTING, 'acme')
        assert result['title'] == 'Analyst'
        assert result['location'] == ''
        assert result['department'] == ''
        assert result['is_remote'] is False

    def test_raw_payload_preserved(self):
        result = transform_workable_job(SAMPLE_POSTING, 'acme')
        assert result['raw_payload'] == SAMPLE_POSTING


class TestFetchJobs:
    @patch('src.discovery.workable.requests.get')
    def test_single_page(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'name': 'Acme Corp', 'jobs': [SAMPLE_POSTING]}
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        jobs = fetch_jobs('acme')
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Strategy & Operations Manager'
        assert jobs[0]['company_name'] == 'Acme Corp'

    @patch('src.discovery.workable.requests.get')
    def test_404_returns_empty(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_get.return_value = mock_resp

        assert fetch_jobs('nonexistent') == []

    @patch('src.discovery.workable.requests.get')
    def test_timeout_returns_empty(self, mock_get):
        import requests
        mock_get.side_effect = requests.Timeout()
        assert fetch_jobs('acme') == []

    @patch('src.discovery.workable.requests.get')
    def test_server_error_returns_empty(self, mock_get):
        import requests
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.raise_for_status.side_effect = requests.HTTPError()
        mock_get.return_value = mock_resp

        assert fetch_jobs('acme') == []

    @patch('src.discovery.workable.requests.get')
    def test_empty_board_returns_empty(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'name': 'Acme Corp', 'jobs': []}
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        assert fetch_jobs('acme') == []


class TestFetchJobsForCompanies:
    @patch('src.discovery.workable.fetch_jobs')
    def test_filters_by_provider(self, mock_fetch):
        mock_fetch.return_value = [{'title': 'Test'}]
        companies = [
            {'ats_provider': 'workable', 'ats_token': 'acme'},
            {'ats_provider': 'greenhouse', 'ats_token': 'other'},
        ]
        jobs = fetch_jobs_for_companies(companies)
        assert len(jobs) == 1
        mock_fetch.assert_called_once_with('acme')

    @patch('src.discovery.workable.fetch_jobs')
    def test_skips_missing_token(self, mock_fetch):
        companies = [{'ats_provider': 'workable', 'ats_token': ''}]
        jobs = fetch_jobs_for_companies(companies)
        assert jobs == []
        mock_fetch.assert_not_called()

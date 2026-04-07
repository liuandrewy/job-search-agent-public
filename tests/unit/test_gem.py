"""Tests for Gem discovery module."""

from unittest.mock import patch, MagicMock

import pytest

from src.discovery.gem import fetch_jobs, fetch_jobs_for_companies, transform_gem_job


SAMPLE_JOB_POST = {
    'id': 'am9icG9zdDpJ8TCGYh93XAC00AkK4gXz',
    'title': 'Director, Business Operations',
    'content': '<p>Lead business operations strategy.</p>',
    'content_plain': 'Lead business operations strategy.',
    'absolute_url': 'https://jobs.gem.com/retool/am9icG9zdDpJ8TCGYh93XAC00AkK4gXz',
    'first_published_at': '2026-03-01T00:00:00Z',
    'departments': [
        {'id': 'd1', 'name': 'Operations'},
        {'id': 'd2', 'name': 'Strategy'},
    ],
    'offices': [
        {'id': 'o1', 'name': 'SF Office', 'location': {'name': 'San Francisco, US'}},
    ],
    'location': {'name': 'San Francisco, United States'},
    'location_type': 'in_office',
    'employment_type': 'full_time',
}

SAMPLE_REMOTE_JOB = {
    'id': 'remote123',
    'title': 'Remote Strategy Lead',
    'content': '',
    'content_plain': '',
    'absolute_url': 'https://jobs.gem.com/testco/remote123',
    'first_published_at': '2026-03-15T00:00:00Z',
    'departments': [],
    'offices': [],
    'location': {'name': 'Remote'},
    'location_type': 'remote',
    'employment_type': 'full_time',
}

SAMPLE_MINIMAL_JOB = {
    'id': 'min1',
    'title': 'Analyst',
}


class TestTransformJob:
    def test_basic_fields(self):
        result = transform_gem_job(SAMPLE_JOB_POST, 'retool')
        assert result['source'] == 'gem_api'
        assert result['source_identifier'] == 'retool'
        assert result['title'] == 'Director, Business Operations'
        assert result['company_name'] == 'Retool'
        assert result['location'] == 'San Francisco, United States'
        assert result['apply_url'] == 'https://jobs.gem.com/retool/am9icG9zdDpJ8TCGYh93XAC00AkK4gXz'
        assert result['posted_at'] == '2026-03-01T00:00:00Z'
        assert result['is_remote'] is False

    def test_department_joining(self):
        result = transform_gem_job(SAMPLE_JOB_POST, 'retool')
        assert result['department'] == 'Operations, Strategy'

    def test_remote_detection(self):
        result = transform_gem_job(SAMPLE_REMOTE_JOB, 'testco')
        assert result['is_remote'] is True

    def test_employment_type_mapping(self):
        result = transform_gem_job(SAMPLE_JOB_POST, 'retool')
        assert result['employment_type'] == 'Full-time'

    def test_description_extraction(self):
        result = transform_gem_job(SAMPLE_JOB_POST, 'retool')
        assert '<p>Lead business' in result['description_html']
        assert result['description_snippet'] == 'Lead business operations strategy.'

    def test_minimal_posting(self):
        result = transform_gem_job(SAMPLE_MINIMAL_JOB, 'testco')
        assert result['title'] == 'Analyst'
        assert result['location'] == ''
        assert result['department'] == ''
        assert result['employment_type'] is None

    def test_office_location_fallback(self):
        """When location.name is empty, join office locations."""
        job = {**SAMPLE_JOB_POST, 'location': {}}
        result = transform_gem_job(job, 'retool')
        assert result['location'] == 'San Francisco, US'

    def test_raw_payload_preserved(self):
        result = transform_gem_job(SAMPLE_JOB_POST, 'retool')
        assert result['raw_payload'] == SAMPLE_JOB_POST


class TestFetchJobs:
    @patch('src.discovery.gem.requests.get')
    def test_success(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [SAMPLE_JOB_POST]
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        jobs = fetch_jobs('retool')
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Director, Business Operations'

    @patch('src.discovery.gem.requests.get')
    def test_404_returns_empty(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_get.return_value = mock_resp

        assert fetch_jobs('nonexistent') == []

    @patch('src.discovery.gem.requests.get')
    def test_timeout_returns_empty(self, mock_get):
        import requests
        mock_get.side_effect = requests.Timeout()
        assert fetch_jobs('retool') == []

    @patch('src.discovery.gem.requests.get')
    def test_server_error_returns_empty(self, mock_get):
        import requests
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.raise_for_status.side_effect = requests.HTTPError()
        mock_get.return_value = mock_resp

        assert fetch_jobs('retool') == []

    @patch('src.discovery.gem.requests.get')
    def test_empty_board_returns_empty(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = []
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        assert fetch_jobs('retool') == []


class TestFetchJobsForCompanies:
    @patch('src.discovery.gem.fetch_jobs')
    def test_filters_by_provider(self, mock_fetch):
        mock_fetch.return_value = [{'title': 'Test'}]
        companies = [
            {'ats_provider': 'gem', 'ats_token': 'retool'},
            {'ats_provider': 'greenhouse', 'ats_token': 'other'},
        ]
        jobs = fetch_jobs_for_companies(companies)
        assert len(jobs) == 1
        mock_fetch.assert_called_once_with('retool')

    @patch('src.discovery.gem.fetch_jobs')
    def test_skips_missing_token(self, mock_fetch):
        companies = [{'ats_provider': 'gem', 'ats_token': ''}]
        assert fetch_jobs_for_companies(companies) == []
        mock_fetch.assert_not_called()

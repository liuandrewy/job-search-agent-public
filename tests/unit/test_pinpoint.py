"""Tests for Pinpoint discovery module."""

from unittest.mock import patch, MagicMock

import pytest

from src.discovery.pinpoint import fetch_jobs, fetch_jobs_for_companies, transform_pinpoint_job


SAMPLE_POSTING = {
    'id': 'post-001',
    'title': 'Head of Operations',
    'description': '<p>Lead operations at scale.</p>',
    'key_responsibilities': '<p>Manage team of 10.</p>',
    'key_responsibilities_header': 'Key Responsibilities',
    'skills_knowledge_expertise': '',
    'benefits': '',
    'url': 'https://acme.pinpointhq.com/en/postings/post-001',
    'location': {'name': 'Austin, TX'},
    'department': {'name': 'Operations'},
    'employment_type': 'Full-time',
    'workplace_type': 'in_office',
    'published_at': '2026-03-01T00:00:00Z',
    'compensation': '$150,000 - $200,000',
    'compensation_currency': 'USD',
    'compensation_minimum': 150000,
    'compensation_maximum': 200000,
}

SAMPLE_REMOTE_POSTING = {
    'id': 'post-002',
    'title': 'Remote Strategy Lead',
    'description': '',
    'url': 'https://acme.pinpointhq.com/en/postings/post-002',
    'location': {'name': 'Remote, US'},
    'department': {'name': 'Strategy'},
    'workplace_type': 'remote',
}

SAMPLE_MINIMAL_POSTING = {
    'id': 'post-003',
    'title': 'Analyst',
}


class TestTransformJob:
    def test_basic_fields(self):
        result = transform_pinpoint_job(SAMPLE_POSTING, 'acme')
        assert result['source'] == 'pinpoint_api'
        assert result['source_identifier'] == 'acme'
        assert result['title'] == 'Head of Operations'
        assert result['company_name'] == 'Acme'
        assert result['location'] == 'Austin, TX'
        assert result['department'] == 'Operations'
        assert result['is_remote'] is False
        assert result['posted_at'] == '2026-03-01T00:00:00Z'

    def test_salary_extraction(self):
        result = transform_pinpoint_job(SAMPLE_POSTING, 'acme')
        assert result['salary_min'] == 150000
        assert result['salary_max'] == 200000
        assert result['salary_currency'] == 'USD'
        assert result['salary_text'] == '$150,000 - $200,000'  # from compensation string field

    def test_remote_detection(self):
        result = transform_pinpoint_job(SAMPLE_REMOTE_POSTING, 'acme')
        assert result['is_remote'] is True

    def test_apply_url(self):
        result = transform_pinpoint_job(SAMPLE_POSTING, 'acme')
        assert result['apply_url'] == 'https://acme.pinpointhq.com/en/postings/post-001'

    def test_description(self):
        result = transform_pinpoint_job(SAMPLE_POSTING, 'acme')
        assert '<p>Lead operations' in result['description_html']
        assert '<h3>Key Responsibilities</h3>' in result['description_html']
        assert 'Lead operations' in result['description_snippet']

    def test_minimal_posting(self):
        result = transform_pinpoint_job(SAMPLE_MINIMAL_POSTING, 'acme')
        assert result['title'] == 'Analyst'
        assert result['location'] == ''
        assert result['department'] == ''
        assert result['salary_min'] is None
        assert result['salary_max'] is None

    def test_raw_payload_preserved(self):
        result = transform_pinpoint_job(SAMPLE_POSTING, 'acme')
        assert result['raw_payload'] == SAMPLE_POSTING


class TestFetchJobs:
    @patch('src.discovery.pinpoint.requests.get')
    def test_success(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'data': [SAMPLE_POSTING]}
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        jobs = fetch_jobs('acme')
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Head of Operations'

    @patch('src.discovery.pinpoint.requests.get')
    def test_404_returns_empty(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_get.return_value = mock_resp

        assert fetch_jobs('nonexistent') == []

    @patch('src.discovery.pinpoint.requests.get')
    def test_timeout_returns_empty(self, mock_get):
        import requests
        mock_get.side_effect = requests.Timeout()
        assert fetch_jobs('acme') == []

    @patch('src.discovery.pinpoint.requests.get')
    def test_empty_board(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'data': []}
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        assert fetch_jobs('acme') == []


class TestFetchJobsForCompanies:
    @patch('src.discovery.pinpoint.fetch_jobs')
    def test_filters_by_provider(self, mock_fetch):
        mock_fetch.return_value = [{'title': 'Test'}]
        companies = [
            {'ats_provider': 'pinpoint', 'ats_token': 'acme'},
            {'ats_provider': 'greenhouse', 'ats_token': 'other'},
        ]
        jobs = fetch_jobs_for_companies(companies)
        assert len(jobs) == 1
        mock_fetch.assert_called_once_with('acme')

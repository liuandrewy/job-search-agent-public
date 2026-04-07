"""Tests for Recruitee discovery module."""

from unittest.mock import patch, MagicMock

import pytest

from src.discovery.recruitee import (
    fetch_jobs, fetch_jobs_for_companies, transform_recruitee_job, _strip_html,
)


SAMPLE_OFFER = {
    'id': 12345,
    'title': 'Strategy & Operations Lead',
    'slug': 'strategy-operations-lead',
    'department': 'Operations',
    'city': 'Austin',
    'country': 'United States',
    'location': 'Austin, TX',
    'description': '<p>Lead strategy and operations.</p>',
    'requirements': '<p>5+ years experience.</p>',
    'published_at': '2026-03-01T00:00:00Z',
    'created_at': '2026-02-28T00:00:00Z',
    'employment_type_code': 'full_time',
    'remote': False,
    'salary_min_amount': 120000,
    'salary_max_amount': 160000,
    'salary_currency': 'USD',
}

SAMPLE_REMOTE_OFFER = {
    'id': 67890,
    'title': 'Remote Ops Manager',
    'slug': 'remote-ops-manager',
    'remote': True,
    'city': '',
    'country': 'US',
}

SAMPLE_MINIMAL_OFFER = {
    'id': 11111,
    'title': 'Analyst',
}


class TestTransformJob:
    def test_basic_fields(self):
        result = transform_recruitee_job(SAMPLE_OFFER, 'acme-corp')
        assert result['source'] == 'recruitee_api'
        assert result['source_identifier'] == 'acme-corp'
        assert result['title'] == 'Strategy & Operations Lead'
        assert result['company_name'] == 'Acme Corp'
        assert result['location'] == 'Austin, United States'
        assert result['department'] == 'Operations'
        assert result['is_remote'] is False
        assert result['posted_at'] == '2026-03-01T00:00:00Z'

    def test_apply_url(self):
        result = transform_recruitee_job(SAMPLE_OFFER, 'acme-corp')
        assert result['apply_url'] == 'https://acme-corp.recruitee.com/o/strategy-operations-lead'

    def test_salary_extraction(self):
        result = transform_recruitee_job(SAMPLE_OFFER, 'acme-corp')
        assert result['salary_min'] == 120000
        assert result['salary_max'] == 160000
        assert result['salary_currency'] == 'USD'

    def test_description_combining(self):
        result = transform_recruitee_job(SAMPLE_OFFER, 'acme-corp')
        assert '<p>Lead strategy' in result['description_html']
        assert '<p>5+ years' in result['description_html']
        assert 'Lead strategy' in result['description_snippet']

    def test_remote_detection(self):
        result = transform_recruitee_job(SAMPLE_REMOTE_OFFER, 'acme-corp')
        assert result['is_remote'] is True

    def test_employment_type_mapping(self):
        result = transform_recruitee_job(SAMPLE_OFFER, 'acme-corp')
        assert result['employment_type'] == 'Full-time'

    def test_minimal_posting(self):
        result = transform_recruitee_job(SAMPLE_MINIMAL_OFFER, 'acme-corp')
        assert result['title'] == 'Analyst'
        assert result['location'] == ''
        assert result['salary_min'] is None
        assert result['salary_max'] is None
        assert result['is_remote'] is False

    def test_raw_payload_preserved(self):
        result = transform_recruitee_job(SAMPLE_OFFER, 'acme-corp')
        assert result['raw_payload'] == SAMPLE_OFFER


class TestFetchJobs:
    @patch('src.discovery.recruitee.requests.get')
    def test_success(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'offers': [SAMPLE_OFFER]}
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        jobs = fetch_jobs('acme-corp')
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Strategy & Operations Lead'

    @patch('src.discovery.recruitee.requests.get')
    def test_404_returns_empty(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_get.return_value = mock_resp

        assert fetch_jobs('nonexistent') == []

    @patch('src.discovery.recruitee.requests.get')
    def test_timeout_returns_empty(self, mock_get):
        import requests
        mock_get.side_effect = requests.Timeout()
        assert fetch_jobs('acme-corp') == []

    @patch('src.discovery.recruitee.requests.get')
    def test_empty_board(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {'offers': []}
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        assert fetch_jobs('acme-corp') == []


class TestFetchJobsForCompanies:
    @patch('src.discovery.recruitee.fetch_jobs')
    def test_filters_by_provider(self, mock_fetch):
        mock_fetch.return_value = [{'title': 'Test'}]
        companies = [
            {'ats_provider': 'recruitee', 'ats_token': 'acme-corp'},
            {'ats_provider': 'greenhouse', 'ats_token': 'other'},
        ]
        jobs = fetch_jobs_for_companies(companies)
        assert len(jobs) == 1
        mock_fetch.assert_called_once_with('acme-corp')

    @patch('src.discovery.recruitee.fetch_jobs')
    def test_skips_missing_token(self, mock_fetch):
        companies = [{'ats_provider': 'recruitee', 'ats_token': ''}]
        assert fetch_jobs_for_companies(companies) == []
        mock_fetch.assert_not_called()


class TestStripHtml:
    def test_removes_tags(self):
        assert _strip_html('<p>Hello <b>world</b></p>') == 'Hello world'

    def test_empty_string(self):
        assert _strip_html('') == ''

    def test_none_input(self):
        assert _strip_html(None) == ''

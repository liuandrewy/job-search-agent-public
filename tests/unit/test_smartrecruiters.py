"""Tests for SmartRecruiters discovery module."""

import json
from unittest.mock import patch, MagicMock

import pytest

from src.discovery.smartrecruiters import (
    fetch_jobs,
    fetch_jobs_for_companies,
    transform_job,
    strip_html,
)


# ─── Fixtures ────────────────────────────────────────────────────────────────

SAMPLE_POSTING = {
    'id': '744000107598315',
    'name': 'Customer Engagement Strategy and Operations Director',
    'company': {'name': 'ServiceNow'},
    'location': {
        'city': 'Austin',
        'region': 'Texas',
        'country': 'US',
    },
    'department': {'label': 'Customer Outcomes'},
    'releasedDate': '2025-12-01T00:00:00Z',
    'createdOn': '2025-11-15T00:00:00Z',
    'jobAd': {
        'sections': {
            'jobDescription': {
                'title': 'Job Description',
                'text': '<p>Lead strategy and operations for customer engagement.</p>',
            },
            'qualifications': {
                'title': 'Qualifications',
                'text': '<p>10+ years experience in strategy or operations.</p>',
            },
            'additionalInformation': {
                'title': 'Additional Information',
                'text': '<p>Work Personas: Flexible.</p>',
            },
        }
    },
}

SAMPLE_REMOTE_POSTING = {
    'id': '744000099999999',
    'name': 'Remote Strategy Lead',
    'company': {'name': 'TestCo'},
    'location': {
        'city': 'Remote',
        'region': '',
        'country': 'US',
    },
    'department': {'label': 'Operations'},
    'releasedDate': '2025-12-01T00:00:00Z',
    'jobAd': {'sections': {}},
}

SAMPLE_MINIMAL_POSTING = {
    'id': '744000000000001',
    'name': 'Analyst',
    'location': {},
    'jobAd': {'sections': {}},
}


def _make_api_response(postings, total=None):
    """Build a SmartRecruiters API response."""
    return {
        'content': postings,
        'totalFound': total if total is not None else len(postings),
    }


# ─── transform_job tests ────────────────────────────────────────────────────

class TestTransformJob:
    def test_basic_fields(self):
        result = transform_job(SAMPLE_POSTING, 'servicenow')
        assert result['source'] == 'smartrecruiters_api'
        assert result['source_identifier'] == 'servicenow'
        assert result['title'] == 'Customer Engagement Strategy and Operations Director'
        assert result['company_name'] == 'ServiceNow'
        assert result['location'] == 'Austin, Texas'
        assert result['department'] == 'Customer Outcomes'
        assert result['external_id'] == '744000107598315'
        assert result['is_remote'] is False
        assert result['posted_at'] == '2025-12-01T00:00:00Z'

    def test_apply_url_format(self):
        result = transform_job(SAMPLE_POSTING, 'servicenow')
        assert result['apply_url'] == 'https://careers.smartrecruiters.com/servicenow/744000107598315'

    def test_description_assembled_from_sections(self):
        result = transform_job(SAMPLE_POSTING, 'servicenow')
        assert '<p>Lead strategy' in result['description_html']
        assert '<p>10+ years' in result['description_html']
        assert '<p>Work Personas' in result['description_html']

    def test_description_snippet_stripped(self):
        result = transform_job(SAMPLE_POSTING, 'servicenow')
        assert '<p>' not in result['description_snippet']
        assert 'Lead strategy' in result['description_snippet']

    def test_remote_detection(self):
        result = transform_job(SAMPLE_REMOTE_POSTING, 'testco')
        assert result['is_remote'] is True
        assert result['location'] == 'Remote'

    def test_minimal_posting(self):
        result = transform_job(SAMPLE_MINIMAL_POSTING, 'testco')
        assert result['title'] == 'Analyst'
        assert result['company_name'] == 'Testco'
        assert result['location'] == ''
        assert result['description_html'] == ''
        assert result['description_snippet'] == ''
        assert result['department'] == ''

    def test_fallback_to_createdOn(self):
        posting = {**SAMPLE_MINIMAL_POSTING, 'createdOn': '2025-06-01T00:00:00Z'}
        result = transform_job(posting, 'testco')
        assert result['posted_at'] == '2025-06-01T00:00:00Z'

    def test_raw_payload_preserved(self):
        result = transform_job(SAMPLE_POSTING, 'servicenow')
        assert result['raw_payload'] == SAMPLE_POSTING


# ─── fetch_jobs tests ───────────────────────────────────────────────────────

class TestFetchJobs:
    @patch('src.discovery.smartrecruiters.requests.get')
    def test_single_page(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = _make_api_response([SAMPLE_POSTING])
        mock_resp.raise_for_status = MagicMock()
        mock_get.return_value = mock_resp

        jobs = fetch_jobs('servicenow')
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Customer Engagement Strategy and Operations Director'

    @patch('src.discovery.smartrecruiters.requests.get')
    def test_pagination(self, mock_get):
        """Should paginate when totalFound > PAGE_SIZE."""
        page1 = _make_api_response([SAMPLE_POSTING] * 100, total=150)
        page2 = _make_api_response([SAMPLE_REMOTE_POSTING] * 50, total=150)

        mock_resp1 = MagicMock()
        mock_resp1.status_code = 200
        mock_resp1.json.return_value = page1
        mock_resp1.raise_for_status = MagicMock()

        mock_resp2 = MagicMock()
        mock_resp2.status_code = 200
        mock_resp2.json.return_value = page2
        mock_resp2.raise_for_status = MagicMock()

        mock_get.side_effect = [mock_resp1, mock_resp2]

        jobs = fetch_jobs('servicenow')
        assert len(jobs) == 150
        assert mock_get.call_count == 2

    @patch('src.discovery.smartrecruiters.requests.get')
    def test_404_returns_empty(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_get.return_value = mock_resp

        jobs = fetch_jobs('nonexistent')
        assert jobs == []

    @patch('src.discovery.smartrecruiters.requests.get')
    def test_timeout_returns_empty(self, mock_get):
        import requests
        mock_get.side_effect = requests.Timeout()

        jobs = fetch_jobs('servicenow')
        assert jobs == []

    @patch('src.discovery.smartrecruiters.requests.get')
    def test_server_error_returns_empty(self, mock_get):
        import requests
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.raise_for_status.side_effect = requests.HTTPError()
        mock_get.return_value = mock_resp

        jobs = fetch_jobs('servicenow')
        assert jobs == []

    @patch('src.discovery.smartrecruiters.requests.get')
    def test_json_error_returns_empty(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.side_effect = ValueError("Bad JSON")
        mock_get.return_value = mock_resp

        jobs = fetch_jobs('servicenow')
        assert jobs == []


# ─── fetch_jobs_for_companies tests ──────────────────────────────────────────

class TestFetchJobsForCompanies:
    @patch('src.discovery.smartrecruiters.fetch_jobs')
    def test_filters_by_provider(self, mock_fetch):
        mock_fetch.return_value = [{'title': 'Test'}]
        companies = [
            {'ats_provider': 'smartrecruiters', 'ats_token': 'servicenow'},
            {'ats_provider': 'greenhouse', 'ats_token': 'other'},
        ]
        jobs = fetch_jobs_for_companies(companies)
        assert len(jobs) == 1
        mock_fetch.assert_called_once_with('servicenow')

    @patch('src.discovery.smartrecruiters.fetch_jobs')
    def test_skips_missing_token(self, mock_fetch):
        companies = [
            {'ats_provider': 'smartrecruiters', 'ats_token': ''},
        ]
        jobs = fetch_jobs_for_companies(companies)
        assert jobs == []
        mock_fetch.assert_not_called()


# ─── strip_html tests ───────────────────────────────────────────────────────

class TestStripHtml:
    def test_removes_tags(self):
        assert strip_html('<p>Hello <b>world</b></p>') == 'Hello world'

    def test_decodes_entities(self):
        assert strip_html('&amp; &lt; &gt;') == '& < >'

    def test_normalizes_whitespace(self):
        assert strip_html('<p>  foo  </p>  <p>  bar  </p>') == 'foo bar'

    def test_empty_string(self):
        assert strip_html('') == ''

    def test_none_input(self):
        assert strip_html(None) == ''

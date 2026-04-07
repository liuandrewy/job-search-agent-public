"""Unit tests for discovery modules."""

import pytest
import requests
from unittest.mock import Mock, patch, MagicMock
from src.discovery import greenhouse, lever, ashby


class TestGreenhouse:
    def test_transform_job_extracts_all_fields(self):
        """Test job transformation includes all required fields."""
        raw_job = {
            'title': 'Strategy Lead',
            'location': {'name': 'Austin, TX'},
            'absolute_url': 'https://boards.greenhouse.io/test/jobs/123',
            'content': '<p>Job description here</p>'
        }

        result = greenhouse.transform_greenhouse_job(raw_job, 'testcompany')

        assert result['source'] == 'greenhouse_api'
        assert result['source_identifier'] == 'testcompany'
        assert result['title'] == 'Strategy Lead'
        assert result['location'] == 'Austin, TX'
        assert result['apply_url'] == 'https://boards.greenhouse.io/test/jobs/123'
        assert 'Job description here' in result['description_snippet']

    def test_transform_job_handles_string_location(self):
        """Test job transformation handles location as string."""
        raw_job = {
            'title': 'Strategy Lead',
            'location': 'Austin, TX',
            'absolute_url': 'https://boards.greenhouse.io/test/jobs/123',
            'content': ''
        }

        result = greenhouse.transform_greenhouse_job(raw_job, 'testcompany')
        assert result['location'] == 'Austin, TX'

    def test_strip_html_removes_tags(self):
        """Test HTML stripping."""
        html = '<p>Hello <strong>world</strong></p>'
        result = greenhouse.strip_html(html)
        assert '<' not in result
        assert 'Hello' in result
        assert 'world' in result

    def test_strip_html_handles_empty(self):
        """Test HTML stripping with empty input."""
        assert greenhouse.strip_html('') == ''
        assert greenhouse.strip_html(None) == ''

    @patch('src.discovery.greenhouse.requests.get')
    def test_fetch_handles_404(self, mock_get):
        """Test 404 returns empty list, not exception."""
        mock_response = Mock()
        mock_response.status_code = 404
        mock_get.return_value = mock_response

        result = greenhouse.fetch_jobs('nonexistent')
        assert result == []

    @patch('src.discovery.greenhouse.requests.get')
    def test_fetch_handles_timeout(self, mock_get):
        """Test timeout returns empty list."""
        import requests
        mock_get.side_effect = requests.Timeout()

        result = greenhouse.fetch_jobs('testcompany')
        assert result == []


class TestLever:
    def test_transform_job_extracts_all_fields(self):
        """Test Lever job transformation."""
        raw_job = {
            'text': 'BizOps Manager',
            'categories': {'location': 'Remote'},
            'hostedUrl': 'https://jobs.lever.co/test/abc',
            'descriptionPlain': 'We are looking for...',
            'description': '<p>We are looking for...</p>'
        }

        result = lever.transform_lever_job(raw_job, 'testcompany')

        assert result['source'] == 'lever_api'
        assert result['title'] == 'BizOps Manager'
        assert result['location'] == 'Remote'
        assert result['apply_url'] == 'https://jobs.lever.co/test/abc'

    def test_transform_job_handles_missing_categories(self):
        """Test transformation with missing categories."""
        raw_job = {
            'text': 'BizOps Manager',
            'hostedUrl': 'https://jobs.lever.co/test/abc',
            'descriptionPlain': 'Description here'
        }

        result = lever.transform_lever_job(raw_job, 'testcompany')
        assert result['location'] == ''

    @patch('src.discovery.lever.requests.get')
    def test_fetch_handles_404(self, mock_get):
        """Test 404 returns empty list."""
        mock_response = Mock()
        mock_response.status_code = 404
        mock_get.return_value = mock_response

        result = lever.fetch_jobs('nonexistent')
        assert result == []

    @patch('src.discovery.lever.requests.get')
    def test_fetch_handles_non_list_response(self, mock_get):
        """Test unexpected response format returns empty list."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.raise_for_status = Mock()
        mock_response.json.return_value = {'error': 'unexpected'}
        mock_get.return_value = mock_response

        result = lever.fetch_jobs('testcompany')
        assert result == []


class TestAshby:
    """Tests for the Ashby Posting API integration."""

    # --- Helpers ---

    def _make_posting_api_job(self, **overrides):
        """Build a realistic Posting API job dict with optional overrides."""
        job = {
            'id': 'abc-123-uuid',
            'title': 'Chief of Staff',
            'location': 'San Francisco Bay Area',
            'department': 'Operations',
            'team': 'Strategy',
            'employmentType': 'FullTime',
            'isRemote': False,
            'workplaceType': 'Hybrid',
            'publishedAt': '2026-03-20T18:00:00Z',
            'jobUrl': 'https://jobs.ashbyhq.com/testcompany/abc-123-uuid',
            'applyUrl': 'https://jobs.ashbyhq.com/testcompany/abc-123-uuid/application',
            'descriptionHtml': '<p>We are looking for a Chief of Staff.</p>',
            'descriptionPlain': 'We are looking for a Chief of Staff.',
            'isListed': True,
            'compensation': None,
            'address': None,
            'secondaryLocations': [],
        }
        job.update(overrides)
        return job

    # --- fetch_jobs tests ---

    @patch('src.discovery.ashby.requests.get')
    def test_fetch_handles_404(self, mock_get):
        """Test 404 returns empty list."""
        mock_response = Mock()
        mock_response.status_code = 404
        mock_get.return_value = mock_response

        result = ashby.fetch_jobs('nonexistent')
        assert result == []

    @patch('src.discovery.ashby.requests.get')
    def test_fetch_handles_timeout(self, mock_get):
        """Test timeout returns empty list."""
        mock_get.side_effect = requests.Timeout()

        result = ashby.fetch_jobs('slow-company')
        assert result == []

    @patch('src.discovery.ashby.requests.get')
    def test_fetch_handles_request_error(self, mock_get):
        """Test generic request error returns empty list."""
        mock_get.side_effect = requests.ConnectionError('DNS failure')

        result = ashby.fetch_jobs('broken-dns')
        assert result == []

    @patch('src.discovery.ashby.requests.get')
    def test_fetch_empty_board(self, mock_get):
        """Test 200 with no jobs returns empty list."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.raise_for_status = Mock()
        mock_response.json.return_value = {'jobs': []}
        mock_get.return_value = mock_response

        result = ashby.fetch_jobs('empty-board')
        assert result == []

    @patch('src.discovery.ashby.requests.get')
    def test_fetch_board_with_jobs(self, mock_get):
        """Test successful fetch transforms all jobs."""
        job1 = self._make_posting_api_job(title='Chief of Staff')
        job2 = self._make_posting_api_job(
            id='def-456',
            title='Strategy Lead',
            jobUrl='https://jobs.ashbyhq.com/testcompany/def-456',
        )

        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.raise_for_status = Mock()
        mock_response.json.return_value = {'jobs': [job1, job2]}
        mock_get.return_value = mock_response

        result = ashby.fetch_jobs('testcompany')

        assert len(result) == 2
        assert result[0]['title'] == 'Chief of Staff'
        assert result[1]['title'] == 'Strategy Lead'

    @patch('src.discovery.ashby.requests.get')
    def test_fetch_uses_posting_api_url(self, mock_get):
        """Test that fetch_jobs calls the Posting API, not HTML scraping."""
        mock_response = Mock()
        mock_response.status_code = 200
        mock_response.raise_for_status = Mock()
        mock_response.json.return_value = {'jobs': []}
        mock_get.return_value = mock_response

        ashby.fetch_jobs('mycompany')

        mock_get.assert_called_once_with(
            'https://api.ashbyhq.com/posting-api/job-board/mycompany?includeCompensation=true',
            timeout=30,
        )

    # --- transform_ashby_job tests ---

    def test_transform_job_extracts_all_fields(self):
        """Test Posting API job transformation maps all expected fields."""
        raw_job = self._make_posting_api_job()
        result = ashby.transform_ashby_job(raw_job, 'testcompany')

        assert result['source'] == 'ashby_api'
        assert result['source_identifier'] == 'testcompany'
        assert result['company_token'] == 'testcompany'
        assert result['title'] == 'Chief of Staff'
        assert result['location'] == 'San Francisco Bay Area'
        assert result['apply_url'] == 'https://jobs.ashbyhq.com/testcompany/abc-123-uuid'
        assert result['description_html'] == '<p>We are looking for a Chief of Staff.</p>'
        assert result['description_snippet'] == 'We are looking for a Chief of Staff.'
        assert result['department'] == 'Operations'
        assert result['team'] == 'Strategy'
        assert result['employment_type'] == 'FullTime'
        assert result['is_remote'] is False
        assert result['posted_at'] == '2026-03-20T18:00:00Z'
        assert result['raw_payload'] == raw_job

    def test_transform_job_handles_missing_fields(self):
        """Test transformation with empty job dict returns safe defaults."""
        result = ashby.transform_ashby_job({}, 'testcompany')

        assert result['title'] == ''
        assert result['location'] == ''
        assert result['apply_url'] == ''
        assert result['description_html'] == ''
        assert result['description_snippet'] == ''
        assert result['department'] == ''
        assert result['team'] == ''
        assert result['employment_type'] is None
        assert result['is_remote'] is False
        assert result['posted_at'] is None

    def test_transform_job_company_name_from_token(self):
        """Test company_name is derived from token via title-case."""
        result = ashby.transform_ashby_job({}, 'athena-intelligence')
        assert result['company_name'] == 'Athena Intelligence'

    def test_transform_job_uses_jobUrl_not_applyUrl(self):
        """Test that apply_url comes from jobUrl (canonical), not applyUrl."""
        raw_job = self._make_posting_api_job(
            jobUrl='https://jobs.ashbyhq.com/co/id1',
            applyUrl='https://jobs.ashbyhq.com/co/id1/application',
        )
        result = ashby.transform_ashby_job(raw_job, 'co')
        assert result['apply_url'] == 'https://jobs.ashbyhq.com/co/id1'

    def test_transform_job_description_snippet_truncated(self):
        """Test description_snippet is truncated to 500 chars."""
        long_text = 'x' * 1000
        raw_job = self._make_posting_api_job(descriptionPlain=long_text)
        result = ashby.transform_ashby_job(raw_job, 'co')
        assert len(result['description_snippet']) == 500

    # --- _parse_posting_api_compensation tests ---

    def test_compensation_none(self):
        """Test None compensation returns empty salary."""
        result = ashby._parse_posting_api_compensation(None)
        assert result['salary_min'] is None
        assert result['salary_max'] is None
        assert result['salary_currency'] == 'USD'
        assert result['salary_text'] is None

    def test_compensation_empty_dict(self):
        """Test empty compensation dict returns empty salary."""
        result = ashby._parse_posting_api_compensation({})
        assert result['salary_min'] is None
        assert result['salary_max'] is None

    def test_compensation_structured_salary(self):
        """Test structured summaryComponents with Salary type."""
        comp = {
            'compensationTierSummary': '$120K - $160K',
            'summaryComponents': [
                {
                    'compensationType': 'Salary',
                    'minValue': 120000,
                    'maxValue': 160000,
                    'currencyCode': 'USD',
                },
                {
                    'compensationType': 'Equity',
                    'minValue': 50000,
                    'maxValue': 100000,
                    'currencyCode': 'USD',
                },
            ],
        }
        result = ashby._parse_posting_api_compensation(comp)
        assert result['salary_min'] == 120000
        assert result['salary_max'] == 160000
        assert result['salary_currency'] == 'USD'
        assert result['salary_text'] == '$120K - $160K'

    def test_compensation_text_fallback(self):
        """Test fallback to text parsing when no structured Salary component."""
        comp = {
            'compensationTierSummary': '$130,000 - $170,000',
            'summaryComponents': [],
        }
        result = ashby._parse_posting_api_compensation(comp)
        assert result['salary_min'] == 130000
        assert result['salary_max'] == 170000
        assert result['salary_text'] == '$130,000 - $170,000'

    def test_compensation_scrapeable_summary_fallback(self):
        """Test scrapeableCompensationSalarySummary used when tier summary absent."""
        comp = {
            'scrapeableCompensationSalarySummary': '$100,000 - $120,000',
            'summaryComponents': [],
        }
        result = ashby._parse_posting_api_compensation(comp)
        assert result['salary_min'] == 100000
        assert result['salary_max'] == 120000

    def test_compensation_prefers_structured_over_text(self):
        """Test structured Salary component is preferred over text parsing."""
        comp = {
            'compensationTierSummary': '$120K - $160K + equity',
            'summaryComponents': [
                {
                    'compensationType': 'Salary',
                    'minValue': 120000,
                    'maxValue': 160000,
                    'currencyCode': 'USD',
                },
            ],
        }
        result = ashby._parse_posting_api_compensation(comp)
        # Should come from structured, not text parse
        assert result['salary_min'] == 120000
        assert result['salary_max'] == 160000

    def test_compensation_non_usd_currency(self):
        """Test non-USD currency is preserved."""
        comp = {
            'summaryComponents': [
                {
                    'compensationType': 'Salary',
                    'minValue': 80000,
                    'maxValue': 100000,
                    'currencyCode': 'GBP',
                },
            ],
        }
        result = ashby._parse_posting_api_compensation(comp)
        assert result['salary_currency'] == 'GBP'

    # --- fetch_jobs_for_companies tests ---

    @patch('src.discovery.ashby.time.sleep')
    @patch('src.discovery.ashby.fetch_jobs')
    def test_fetch_jobs_for_companies_filters_by_provider(self, mock_fetch, mock_sleep):
        """Test only ashby-provider companies are fetched."""
        companies = [
            {'ats_provider': 'ashby', 'ats_token': 'co1'},
            {'ats_provider': 'greenhouse', 'ats_token': 'co2'},
            {'ats_provider': 'ashby', 'ats_token': 'co3'},
        ]
        mock_fetch.return_value = []

        ashby.fetch_jobs_for_companies(companies)

        assert mock_fetch.call_count == 2
        mock_fetch.assert_any_call('co1')
        mock_fetch.assert_any_call('co3')

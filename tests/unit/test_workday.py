"""Unit tests for Workday discovery module."""

import pytest
from unittest.mock import patch, MagicMock

from src.discovery.workday import fetch_jobs, transform_workday_job, check_workday_board, parse_workday_date


class TestFetchJobs:
    """Tests for fetch_jobs function."""

    @patch('src.discovery.workday.requests.post')
    def test_fetch_jobs_single_page(self, mock_post):
        """Single page of results returns transformed jobs."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'total': 2,
            'jobPostings': [
                {
                    'title': 'Strategy Analyst',
                    'externalPath': '/job/Strategy-Analyst_R12345',
                    'locationsText': 'Austin, TX',
                    'postedOn': '2026-01-15',
                    'bulletFields': ['Full-time']
                },
                {
                    'title': 'Operations Manager',
                    'externalPath': '/job/Ops-Manager_R12346',
                    'locationsText': 'Remote',
                    'postedOn': '2026-01-16',
                    'bulletFields': ['Full-time', 'Remote']
                }
            ]
        }
        mock_post.return_value = mock_response

        jobs = fetch_jobs('https://acme.wd1.myworkdayjobs.com/External')

        assert len(jobs) == 2
        assert jobs[0]['title'] == 'Strategy Analyst'
        assert jobs[1]['title'] == 'Operations Manager'
        assert jobs[0]['source'] == 'workday_api'

    @patch('src.discovery.workday.requests.post')
    @patch('src.discovery.workday.time.sleep')
    def test_fetch_jobs_paginates(self, mock_sleep, mock_post):
        """Multiple pages are fetched until all jobs collected."""
        page1_response = MagicMock()
        page1_response.status_code = 200
        page1_response.json.return_value = {
            'total': 25,
            'jobPostings': [
                {'title': f'Job {i}', 'externalPath': f'/job/J_{i}', 'locationsText': '', 'postedOn': None}
                for i in range(20)
            ]
        }

        page2_response = MagicMock()
        page2_response.status_code = 200
        page2_response.json.return_value = {
            'total': 25,
            'jobPostings': [
                {'title': f'Job {i}', 'externalPath': f'/job/J_{i}', 'locationsText': '', 'postedOn': None}
                for i in range(20, 25)
            ]
        }

        mock_post.side_effect = [page1_response, page2_response]

        jobs = fetch_jobs('https://acme.wd1.myworkdayjobs.com/External')

        assert len(jobs) == 25
        assert mock_post.call_count == 2
        mock_sleep.assert_called_once_with(0.2)

    @patch('src.discovery.workday.requests.post')
    def test_fetch_jobs_stops_when_no_postings(self, mock_post):
        """Empty jobPostings list returns empty result."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            'total': 0,
            'jobPostings': []
        }
        mock_post.return_value = mock_response

        jobs = fetch_jobs('https://acme.wd1.myworkdayjobs.com/External')

        assert jobs == []

    def test_fetch_jobs_invalid_url_format(self):
        """Invalid URL returns empty list without crashing."""
        jobs = fetch_jobs('https://example.com/not-workday')
        assert jobs == []

    @patch('src.discovery.workday.requests.post')
    def test_fetch_jobs_handles_404(self, mock_post):
        """404 response returns empty list."""
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_post.return_value = mock_response

        jobs = fetch_jobs('https://acme.wd1.myworkdayjobs.com/External')

        assert jobs == []

    @patch('src.discovery.workday.requests.post')
    def test_fetch_jobs_handles_timeout(self, mock_post):
        """Timeout returns partial results collected so far."""
        import requests as req

        page1_response = MagicMock()
        page1_response.status_code = 200
        page1_response.json.return_value = {
            'total': 40,
            'jobPostings': [
                {'title': f'Job {i}', 'externalPath': f'/job/J_{i}', 'locationsText': '', 'postedOn': None}
                for i in range(20)
            ]
        }

        mock_post.side_effect = [page1_response, req.Timeout('timed out')]

        jobs = fetch_jobs('https://acme.wd1.myworkdayjobs.com/External')

        # Should return the 20 jobs from the first page
        assert len(jobs) == 20


class TestTransformWorkdayJob:
    """Tests for transform_workday_job function."""

    def test_transform_complete_job(self):
        """Full job dict maps all fields correctly."""
        raw = {
            'title': 'Chief of Staff',
            'externalPath': '/job/CoS_R99999',
            'locationsText': 'Austin, TX',
            'postedOn': '2026-02-01',
            'bulletFields': ['Full-time', 'Mid-Senior level']
        }

        result = transform_workday_job(raw, 'dell', 'External', '1')

        assert result['title'] == 'Chief of Staff'
        assert result['source'] == 'workday_api'
        assert result['source_identifier'] == 'dell/External'
        assert result['company_name'] == 'Dell'
        assert result['location'] == 'Austin, TX'
        assert result['posted_at'] == '2026-02-01'
        assert result['apply_url'] == 'https://dell.wd1.myworkdayjobs.com/External/job/CoS_R99999'
        assert result['description_snippet'] == 'Full-time'
        assert result['raw_payload'] == raw

    def test_transform_job_missing_fields(self):
        """Minimal job dict uses defaults without crashing."""
        raw = {}

        result = transform_workday_job(raw, 'acme', 'careers', '5')

        assert result['title'] == ''
        assert result['location'] == ''
        assert result['posted_at'] is None
        assert result['description_snippet'] == ''
        assert result['salary_min'] is None
        assert result['salary_max'] is None
        assert result['source'] == 'workday_api'

    def test_transform_job_builds_correct_url(self):
        """apply_url format is https://{company}.wd{N}.myworkdayjobs.com/{site}{externalPath}."""
        raw = {'externalPath': '/en-US/job/Senior-Analyst_REQ-2024-001'}

        result = transform_workday_job(raw, 'tesla', 'External', '2')

        assert result['apply_url'] == 'https://tesla.wd2.myworkdayjobs.com/External/en-US/job/Senior-Analyst_REQ-2024-001'

    def test_source_is_workday_api(self):
        """Source field is always 'workday_api'."""
        result = transform_workday_job({}, 'x', 'y', '1')
        assert result['source'] == 'workday_api'


class TestCheckWorkdayBoard:
    """Tests for check_workday_board function."""

    @patch('src.discovery.workday.requests.post')
    def test_check_board_returns_total(self, mock_post):
        """Successful response returns total job count."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {'total': 42}
        mock_post.return_value = mock_response

        count = check_workday_board('https://dell.wd1.myworkdayjobs.com/External')

        assert count == 42

    @patch('src.discovery.workday.requests.post')
    def test_check_board_returns_zero_on_error(self, mock_post):
        """Exception returns 0."""
        mock_post.side_effect = Exception('connection failed')

        count = check_workday_board('https://dell.wd1.myworkdayjobs.com/External')

        assert count == 0


class TestParseWorkdayDate:
    """Tests for parse_workday_date function."""

    def test_none_returns_none(self):
        assert parse_workday_date(None) is None

    def test_empty_string_returns_none(self):
        assert parse_workday_date('') is None

    def test_iso_date_passes_through(self):
        assert parse_workday_date('2026-02-01') == '2026-02-01'

    def test_iso_datetime_passes_through(self):
        assert parse_workday_date('2026-02-01T10:30:00Z') == '2026-02-01T10:30:00Z'

    def test_posted_today(self):
        result = parse_workday_date('Posted Today')
        assert result is not None
        assert '2026-02-' in result  # Should be today's date

    def test_posted_yesterday(self):
        result = parse_workday_date('Posted Yesterday')
        assert result is not None

    def test_posted_days_ago(self):
        result = parse_workday_date('Posted 10 Days Ago')
        assert result is not None

    def test_posted_days_ago_with_plus(self):
        result = parse_workday_date('Posted 30+ Days Ago')
        assert result is not None

    def test_posted_weeks_ago(self):
        result = parse_workday_date('Posted 2 Weeks Ago')
        assert result is not None

    def test_posted_month_ago(self):
        result = parse_workday_date('Posted 1 Month Ago')
        assert result is not None

    def test_unrecognized_format_returns_none(self):
        assert parse_workday_date('Some random text') is None

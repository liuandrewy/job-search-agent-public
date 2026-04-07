"""Tests for the cookie-based Indeed HTTP scraper."""

import pytest
from bs4 import BeautifulSoup

from src.discovery.indeed_http import (
    _extract_jobs_from_soup,
    _extract_job_from_card,
    _fetch_single_page,
    build_search_url,
    normalize_for_raw_jobs,
    IndeedBlockedError,
)


# --- HTML Fixtures ---

INDEED_JOB_CARD_HTML = """
<div class="job_seen_beacon">
  <div data-jk="abc123def">
    <h2 class="jobTitle">
      <span title="Strategy &amp; Operations Manager">Strategy &amp; Operations Manager</span>
    </h2>
    <span data-testid="company-name">Acme Corp</span>
    <div data-testid="text-location">Austin, TX</div>
    <div class="salary-snippet-container">$120,000 - $150,000 a year</div>
    <div class="job-snippet">Lead strategy and operations initiatives across the org.</div>
    <span class="date">Posted 3 days ago</span>
  </div>
</div>
"""

INDEED_JOB_CARD_MINIMAL_HTML = """
<div class="job_seen_beacon">
  <div data-jk="xyz789">
    <h2 class="jobTitle">
      <a class="jcs-JobTitle">Chief of Staff</a>
    </h2>
    <span class="companyName">StartupCo</span>
    <div class="companyLocation">Remote</div>
  </div>
</div>
"""

INDEED_SEARCH_RESULTS_HTML = f"""
<html>
<body>
  <div class="jobsearch-ResultsList">
    {INDEED_JOB_CARD_HTML}
    {INDEED_JOB_CARD_MINIMAL_HTML}
  </div>
  <a data-testid="pagination-page-next" href="/jobs?start=10">Next</a>
</body>
</html>
"""

INDEED_SEARCH_NO_NEXT_HTML = f"""
<html>
<body>
  <div class="jobsearch-ResultsList">
    {INDEED_JOB_CARD_HTML}
  </div>
</body>
</html>
"""

INDEED_CAPTCHA_HTML = """
<html>
<body>
  <h1>Before you continue...</h1>
  <p>We detected unusual traffic from your computer network.</p>
  <p>Please verify you are human.</p>
</body>
</html>
"""

INDEED_EMPTY_RESULTS_HTML = """
<html>
<body>
  <div class="jobsearch-ResultsList">
  </div>
</body>
</html>
"""


class TestBuildSearchUrl:
    def test_basic_url(self):
        url = build_search_url("strategy operations", "Austin, TX")
        assert "indeed.com/jobs?" in url
        assert "q=strategy+operations" in url
        assert "l=Austin" in url
        assert "start=0" in url
        assert "fromage=14" in url

    def test_pagination(self):
        url = build_search_url("ops", "Austin, TX", start=20)
        assert "start=20" in url

    def test_custom_fromage(self):
        url = build_search_url("ops", "Austin, TX", fromage=7)
        assert "fromage=7" in url


class TestExtractJobsFromSoup:
    def test_extracts_multiple_jobs(self):
        soup = BeautifulSoup(INDEED_SEARCH_RESULTS_HTML, 'html.parser')
        jobs = _extract_jobs_from_soup(soup, "strategy operations")
        assert len(jobs) == 2

    def test_first_job_full_fields(self):
        soup = BeautifulSoup(INDEED_SEARCH_RESULTS_HTML, 'html.parser')
        jobs = _extract_jobs_from_soup(soup, "strategy operations")
        job = jobs[0]

        assert job['source'] == 'indeed'
        assert job['source_identifier'] == 'abc123def'
        assert job['title'] == 'Strategy & Operations Manager'
        assert job['company_name'] == 'Acme Corp'
        assert job['location'] == 'Austin, TX'
        assert job['apply_url'] == 'https://www.indeed.com/viewjob?jk=abc123def'
        assert 'strategy and operations' in job['description_snippet'].lower()
        assert job['salary_text'] == '$120,000 - $150,000 a year'
        assert job['salary_min'] is not None
        assert job['salary_max'] is not None
        assert job['is_remote'] is False

    def test_minimal_job_card(self):
        soup = BeautifulSoup(INDEED_SEARCH_RESULTS_HTML, 'html.parser')
        jobs = _extract_jobs_from_soup(soup, "chief of staff")
        job = jobs[1]

        assert job['source_identifier'] == 'xyz789'
        assert job['title'] == 'Chief of Staff'
        assert job['company_name'] == 'StartupCo'
        assert job['location'] == 'Remote'
        assert job['is_remote'] is True

    def test_empty_results(self):
        soup = BeautifulSoup(INDEED_EMPTY_RESULTS_HTML, 'html.parser')
        jobs = _extract_jobs_from_soup(soup, "test")
        assert len(jobs) == 0

    def test_deduplication_by_job_key(self):
        """Same job card duplicated should both be extracted (dedup happens upstream)."""
        html = f"""
        <html><body>
          {INDEED_JOB_CARD_HTML}
          {INDEED_JOB_CARD_HTML}
        </body></html>
        """
        soup = BeautifulSoup(html, 'html.parser')
        jobs = _extract_jobs_from_soup(soup, "test")
        # Both cards are extracted — dedup happens in fetch_indeed_authenticated
        assert len(jobs) == 2
        assert jobs[0]['source_identifier'] == jobs[1]['source_identifier']


class TestExtractJobFromCard:
    def test_missing_title_returns_none(self):
        html = '<div class="job_seen_beacon"><div data-jk="abc"></div></div>'
        soup = BeautifulSoup(html, 'html.parser')
        card = soup.select_one('.job_seen_beacon')
        result = _extract_job_from_card(card, "test")
        assert result is None

    def test_missing_job_key_returns_none(self):
        html = '<div class="job_seen_beacon"><h2 class="jobTitle"><span title="Test">Test</span></h2></div>'
        soup = BeautifulSoup(html, 'html.parser')
        card = soup.select_one('.job_seen_beacon')
        result = _extract_job_from_card(card, "test")
        assert result is None  # No job_key means no apply_url

    def test_salary_parsing(self):
        soup = BeautifulSoup(INDEED_JOB_CARD_HTML, 'html.parser')
        card = soup.select_one('.job_seen_beacon')
        job = _extract_job_from_card(card, "test")
        assert job is not None
        assert job['salary_min'] == 120000
        assert job['salary_max'] == 150000

    def test_remote_detection(self):
        html = """
        <div class="job_seen_beacon">
          <div data-jk="rem1">
            <h2 class="jobTitle"><span title="Remote Ops">Remote Ops</span></h2>
            <span data-testid="company-name">RemoteCo</span>
            <div data-testid="text-location">Remote in Austin, TX</div>
          </div>
        </div>
        """
        soup = BeautifulSoup(html, 'html.parser')
        card = soup.select_one('.job_seen_beacon')
        job = _extract_job_from_card(card, "test")
        assert job['is_remote'] is True

    def test_job_schema_keys(self):
        soup = BeautifulSoup(INDEED_JOB_CARD_HTML, 'html.parser')
        card = soup.select_one('.job_seen_beacon')
        job = _extract_job_from_card(card, "test")
        expected_keys = {
            'source', 'source_identifier', 'title', 'company_name',
            'location', 'apply_url', 'description_snippet', 'posted_text',
            'is_remote', 'salary_min', 'salary_max', 'salary_currency',
            'salary_text', 'search_query', 'raw_payload',
        }
        assert set(job.keys()) == expected_keys


class TestBlockingDetection:
    def test_captcha_raises_blocked_error(self):
        """Mock a session that returns CAPTCHA page."""
        from unittest.mock import MagicMock, patch

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = INDEED_CAPTCHA_HTML
        mock_response.raise_for_status = MagicMock()

        mock_session = MagicMock()
        mock_session.get.return_value = mock_response

        with pytest.raises(IndeedBlockedError):
            _fetch_single_page(mock_session, "https://indeed.com/jobs?q=test", "test")

    def test_403_raises_blocked_error(self):
        from unittest.mock import MagicMock

        mock_response = MagicMock()
        mock_response.status_code = 403

        mock_session = MagicMock()
        mock_session.get.return_value = mock_response

        with pytest.raises(IndeedBlockedError):
            _fetch_single_page(mock_session, "https://indeed.com/jobs?q=test", "test")


class TestNormalizeForRawJobs:
    def test_normalize_basic(self):
        jobs = [{
            'source': 'indeed',
            'source_identifier': 'abc123',
            'title': 'Ops Manager',
            'company_name': 'TestCo',
            'apply_url': 'https://indeed.com/viewjob?jk=abc123',
            'description_snippet': 'Great job',
            'is_remote': False,
            'raw_payload': {'job_key': 'abc123', 'posted_text': '3 days ago'},
        }]
        result = normalize_for_raw_jobs(jobs, 'run-123')
        assert len(result) == 1
        row = result[0]
        assert row['source'] == 'indeed'
        assert row['title'] == 'Ops Manager'
        assert row['external_id'] == 'abc123'
        assert row['company_token'] == 'indeed'
        assert row['raw_payload'] == {'job_key': 'abc123', 'posted_text': '3 days ago'}

    def test_normalize_empty_list(self):
        result = normalize_for_raw_jobs([], 'run-123')
        assert result == []

    def test_normalize_preserves_all_fields(self):
        jobs = [{
            'source': 'indeed',
            'source_identifier': 'xyz',
            'title': 'CoS',
            'apply_url': 'https://indeed.com/viewjob?jk=xyz',
            'description_snippet': 'Chief of Staff role',
            'is_remote': True,
            'raw_payload': {'job_key': 'xyz'},
        }]
        result = normalize_for_raw_jobs(jobs, 'run-456')
        row = result[0]
        expected_keys = {
            'source', 'title', 'apply_url', 'description_snippet',
            'company_token', 'external_id', 'raw_payload',
            'department', 'posted_at', 'employment_type', 'is_remote',
        }
        assert set(row.keys()) == expected_keys

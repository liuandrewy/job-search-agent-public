"""Unit tests for BuiltIn Austin discovery module."""

import pytest
from unittest.mock import patch, MagicMock

from src.discovery.builtin import (
    parse_jsonld_from_html,
    parse_company_from_html,
    _clean_html,
    _extract_jsonld_location,
    _transform_jsonld_job,
    fetch_jobs,
    _fetch_jobs_page,
    _parse_html_jobs,
    extract_ats_from_apply_url,
)


class TestJsonLdParsing:
    """Tests for JSON-LD job posting parsing."""

    def test_parse_jsonld_job_posting(self):
        """Test parsing a valid JSON-LD JobPosting."""
        html = '''
        <html>
        <head>
            <script type="application/ld+json">
            {
                "@context": "https://schema.org",
                "@type": "JobPosting",
                "title": "Senior Strategy Manager",
                "description": "<p>We are looking for a <strong>Senior Strategy Manager</strong> to join our team.</p>",
                "hiringOrganization": {
                    "@type": "Organization",
                    "name": "Acme Corp"
                },
                "jobLocation": {
                    "@type": "Place",
                    "address": {
                        "@type": "PostalAddress",
                        "addressLocality": "Austin",
                        "addressRegion": "TX",
                        "addressCountry": "US"
                    }
                },
                "url": "https://boards.greenhouse.io/acmecorp/jobs/123456"
            }
            </script>
        </head>
        <body></body>
        </html>
        '''

        jobs = parse_jsonld_from_html(html)

        assert len(jobs) == 1
        job = jobs[0]
        assert job['title'] == 'Senior Strategy Manager'
        assert job['company_name'] == 'Acme Corp'
        assert job['location'] == 'Austin, TX, US'
        assert job['apply_url'] == 'https://boards.greenhouse.io/acmecorp/jobs/123456'
        assert 'Senior Strategy Manager' in job['description_snippet']
        assert job['source'] == 'builtin'
        assert job['source_identifier'] == 'builtinaustin.com'

    def test_parse_multiple_jsonld_jobs(self):
        """Test parsing multiple JSON-LD JobPostings in an array."""
        html = '''
        <html>
        <head>
            <script type="application/ld+json">
            [
                {
                    "@type": "JobPosting",
                    "title": "BizOps Manager",
                    "hiringOrganization": {"name": "TechCo"},
                    "url": "https://jobs.lever.co/techco/abc123"
                },
                {
                    "@type": "JobPosting",
                    "title": "Chief of Staff",
                    "hiringOrganization": {"name": "StartupXYZ"},
                    "url": "https://jobs.ashbyhq.com/startupxyz/def456"
                }
            ]
            </script>
        </head>
        <body></body>
        </html>
        '''

        jobs = parse_jsonld_from_html(html)

        assert len(jobs) == 2
        assert jobs[0]['title'] == 'BizOps Manager'
        assert jobs[0]['company_name'] == 'TechCo'
        assert jobs[1]['title'] == 'Chief of Staff'
        assert jobs[1]['company_name'] == 'StartupXYZ'

    def test_parse_jsonld_skips_non_job_posting(self):
        """Test that non-JobPosting JSON-LD is ignored."""
        html = '''
        <html>
        <head>
            <script type="application/ld+json">
            {
                "@type": "Organization",
                "name": "Some Company"
            }
            </script>
        </head>
        <body></body>
        </html>
        '''

        jobs = parse_jsonld_from_html(html)
        assert len(jobs) == 0

    def test_parse_jsonld_handles_malformed_json(self):
        """Test graceful handling of malformed JSON."""
        html = '''
        <html>
        <head>
            <script type="application/ld+json">
            { invalid json here }
            </script>
        </head>
        <body></body>
        </html>
        '''

        jobs = parse_jsonld_from_html(html)
        assert len(jobs) == 0  # Should not raise, just return empty

    def test_parse_jsonld_handles_missing_fields(self):
        """Test handling of JobPosting with minimal fields."""
        html = '''
        <html>
        <head>
            <script type="application/ld+json">
            {
                "@type": "JobPosting",
                "title": "Operations Lead"
            }
            </script>
        </head>
        <body></body>
        </html>
        '''

        jobs = parse_jsonld_from_html(html)

        assert len(jobs) == 1
        job = jobs[0]
        assert job['title'] == 'Operations Lead'
        assert job['company_name'] == ''
        assert job['location'] == ''
        assert job['apply_url'] == ''

    def test_parse_jsonld_missing_title_skipped(self):
        """Test that jobs without title are skipped."""
        html = '''
        <html>
        <head>
            <script type="application/ld+json">
            {
                "@type": "JobPosting",
                "hiringOrganization": {"name": "No Title Corp"}
            }
            </script>
        </head>
        <body></body>
        </html>
        '''

        jobs = parse_jsonld_from_html(html)
        assert len(jobs) == 0


class TestLocationExtraction:
    """Tests for JSON-LD location extraction."""

    def test_extract_full_address(self):
        """Test extracting location from full address object."""
        location_data = {
            "address": {
                "addressLocality": "Austin",
                "addressRegion": "TX",
                "addressCountry": "USA"
            }
        }

        result = _extract_jsonld_location(location_data)
        assert result == "Austin, TX, USA"

    def test_extract_partial_address(self):
        """Test extracting location with missing fields."""
        location_data = {
            "address": {
                "addressLocality": "Austin",
                "addressRegion": "TX"
            }
        }

        result = _extract_jsonld_location(location_data)
        assert result == "Austin, TX"

    def test_extract_string_location(self):
        """Test extracting location from string."""
        result = _extract_jsonld_location("Remote")
        assert result == "Remote"

    def test_extract_location_with_name(self):
        """Test extracting location from name field."""
        location_data = {"name": "Austin, Texas"}
        result = _extract_jsonld_location(location_data)
        assert result == "Austin, Texas"

    def test_extract_location_from_list(self):
        """Test extracting location from array (takes first)."""
        location_data = [
            {"address": {"addressLocality": "Austin"}},
            {"address": {"addressLocality": "Dallas"}}
        ]
        result = _extract_jsonld_location(location_data)
        assert result == "Austin"

    def test_extract_empty_location(self):
        """Test handling empty location data."""
        assert _extract_jsonld_location(None) == ''
        assert _extract_jsonld_location({}) == ''
        assert _extract_jsonld_location([]) == ''


class TestCompanyParsing:
    """Tests for company page HTML parsing."""

    def test_parse_company_with_careers_link(self):
        """Test parsing company info with careers link."""
        html = '''
        <html>
        <body>
            <h1>Acme Corporation</h1>
            <a href="https://acme.com" rel="noopener">Website</a>
            <a href="https://boards.greenhouse.io/acme">View Careers</a>
        </body>
        </html>
        '''

        result = parse_company_from_html(html)

        assert result is not None
        assert result['name'] == 'Acme Corporation'
        assert 'greenhouse' in result['careers_url']

    def test_parse_company_minimal(self):
        """Test parsing company with minimal info."""
        html = '''
        <html>
        <body>
            <h1>Simple Startup</h1>
        </body>
        </html>
        '''

        result = parse_company_from_html(html)

        assert result is not None
        assert result['name'] == 'Simple Startup'

    def test_parse_company_no_name_fails(self):
        """Test that parsing fails without company name."""
        html = '''
        <html>
        <body>
            <p>Some random content</p>
        </body>
        </html>
        '''

        result = parse_company_from_html(html)
        assert result is None


class TestHtmlCleaning:
    """Tests for HTML cleaning utility."""

    def test_clean_html_removes_tags(self):
        """Test that HTML tags are removed."""
        html = '<p>This is <strong>bold</strong> text.</p>'
        result = _clean_html(html)
        assert result == 'This is bold text.'

    def test_clean_html_normalizes_whitespace(self):
        """Test that whitespace is normalized."""
        html = '<p>Multiple   spaces</p>  <p>and   lines</p>'
        result = _clean_html(html)
        assert result == 'Multiple spaces and lines'

    def test_clean_html_handles_entities(self):
        """Test that HTML entities are decoded."""
        html = 'AT&amp;T and&nbsp;spaces'
        result = _clean_html(html)
        assert result == 'AT&T and spaces'

    def test_clean_html_handles_empty(self):
        """Test handling of empty/None input."""
        assert _clean_html('') == ''
        assert _clean_html(None) == ''


class TestTransformJsonldJob:
    """Tests for job transformation."""

    def test_transform_complete_job(self):
        """Test transforming a complete JSON-LD job."""
        data = {
            '@type': 'JobPosting',
            'title': 'Strategy Director',
            'description': '<p>Lead strategy initiatives.</p>',
            'hiringOrganization': {'name': 'BigCorp'},
            'jobLocation': {
                'address': {
                    'addressLocality': 'Austin',
                    'addressRegion': 'TX'
                }
            },
            'url': 'https://jobs.lever.co/bigcorp/12345'
        }

        result = _transform_jsonld_job(data)

        assert result is not None
        assert result['title'] == 'Strategy Director'
        assert result['company_name'] == 'BigCorp'
        assert result['location'] == 'Austin, TX'
        assert result['apply_url'] == 'https://jobs.lever.co/bigcorp/12345'
        assert result['source'] == 'builtin'
        assert result['raw_payload'] == data

    def test_transform_job_with_string_organization(self):
        """Test handling hiringOrganization as string."""
        data = {
            'title': 'Ops Manager',
            'hiringOrganization': 'StringCorp'
        }

        result = _transform_jsonld_job(data)
        assert result['company_name'] == 'StringCorp'

    def test_transform_job_missing_title_returns_none(self):
        """Test that job without title returns None."""
        data = {
            'hiringOrganization': {'name': 'NoTitleCorp'}
        }

        result = _transform_jsonld_job(data)
        assert result is None


# --- HTML with JSON-LD for mocking responses ---
SAMPLE_JSONLD_HTML = '''
<html>
<head>
    <script type="application/ld+json">
    {
        "@type": "JobPosting",
        "title": "Strategy Manager",
        "hiringOrganization": {"name": "TestCo"},
        "url": "https://boards.greenhouse.io/testco/jobs/111"
    }
    </script>
</head>
<body></body>
</html>
'''

SAMPLE_HTML_CARDS = '''
<html>
<body>
    <div data-id="job-card">
        <a data-id="job-card-title" href="/job/strategy-lead-123">Strategy Lead</a>
        <a data-id="company-title" href="/company/acme">Acme Inc</a>
        <span>Austin, TX</span>
    </div>
    <div data-id="job-card">
        <a data-id="job-card-title" href="/job/ops-manager-456">Ops Manager</a>
        <a data-id="company-title" href="/company/beta">Beta Corp</a>
        <span>Remote</span>
    </div>
</body>
</html>
'''

EMPTY_HTML = '<html><body></body></html>'


def _mock_response(text, status_code=200):
    """Helper to create a mock requests response."""
    resp = MagicMock()
    resp.text = text
    resp.status_code = status_code
    resp.raise_for_status = MagicMock()
    if status_code >= 400:
        resp.raise_for_status.side_effect = Exception(f"HTTP {status_code}")
    return resp


class TestFetchJobs:
    """Tests for the top-level fetch_jobs function."""

    @patch('src.discovery.builtin.get_param', return_value=[])
    @patch('src.discovery.builtin._create_session')
    @patch('src.discovery.builtin.time.sleep')
    def test_fetch_jobs_single_page(self, mock_sleep, mock_session_factory, mock_param):
        """Fetch returns jobs from a single page of JSON-LD (unfiltered fallback)."""
        session = MagicMock()
        mock_session_factory.return_value = session
        session.get.return_value = _mock_response(SAMPLE_JSONLD_HTML)

        jobs = fetch_jobs(max_pages=1)

        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Strategy Manager'
        session.get.assert_called_once()

    @patch('src.discovery.builtin.get_param', return_value=[])
    @patch('src.discovery.builtin._create_session')
    @patch('src.discovery.builtin.time.sleep')
    def test_fetch_jobs_stops_on_empty_page(self, mock_sleep, mock_session_factory, mock_param):
        """Loop stops when a page returns no jobs (unfiltered fallback)."""
        session = MagicMock()
        mock_session_factory.return_value = session
        session.get.side_effect = [
            _mock_response(SAMPLE_JSONLD_HTML),
            _mock_response(EMPTY_HTML),
        ]

        jobs = fetch_jobs(max_pages=5)

        assert len(jobs) == 1
        assert session.get.call_count == 2

    @patch('src.discovery.builtin.get_param', return_value=[])
    @patch('src.discovery.builtin._create_session')
    @patch('src.discovery.builtin.time.sleep')
    def test_fetch_jobs_respects_max_pages(self, mock_sleep, mock_session_factory, mock_param):
        """Iteration stops at max_pages even if pages still have jobs (unfiltered fallback)."""
        session = MagicMock()
        mock_session_factory.return_value = session
        session.get.return_value = _mock_response(SAMPLE_JSONLD_HTML)

        jobs = fetch_jobs(max_pages=3)

        assert session.get.call_count == 3
        assert len(jobs) == 3

    @patch('src.discovery.builtin.get_param', return_value=[])
    @patch('src.discovery.builtin._create_session')
    def test_fetch_jobs_handles_request_error(self, mock_session_factory, mock_param):
        """ConnectionError returns empty list, no crash."""
        session = MagicMock()
        mock_session_factory.return_value = session
        session.get.side_effect = ConnectionError("DNS failure")

        jobs = fetch_jobs(max_pages=2)

        assert jobs == []

    @patch('src.discovery.builtin.get_param', return_value=[])
    @patch('src.discovery.builtin._create_session')
    def test_fetch_jobs_handles_http_error(self, mock_session_factory, mock_param):
        """HTTP 500 returns empty list, no crash."""
        session = MagicMock()
        mock_session_factory.return_value = session
        session.get.return_value = _mock_response('', status_code=500)

        jobs = fetch_jobs(max_pages=1)

        assert jobs == []


class TestFetchJobsPage:
    """Tests for _fetch_jobs_page."""

    def test_prefers_jsonld_over_html(self):
        """When page has both JSON-LD and HTML cards, JSON-LD is used."""
        html = '''
        <html>
        <head>
            <script type="application/ld+json">
            {"@type": "JobPosting", "title": "JSON-LD Job", "hiringOrganization": {"name": "Co"}, "url": "https://example.com/1"}
            </script>
        </head>
        <body>
            <div data-id="job-card">
                <a data-id="job-card-title" href="/job/html-job-1">HTML Job</a>
            </div>
        </body>
        </html>
        '''
        session = MagicMock()
        session.get.return_value = _mock_response(html)

        jobs = _fetch_jobs_page(session, 1)

        assert len(jobs) == 1
        assert jobs[0]['title'] == 'JSON-LD Job'

    def test_falls_back_to_html_when_no_jsonld(self):
        """Without JSON-LD script tags, HTML parsing is used."""
        session = MagicMock()
        session.get.return_value = _mock_response(SAMPLE_HTML_CARDS)

        jobs = _fetch_jobs_page(session, 1)

        assert len(jobs) == 2
        assert jobs[0]['title'] == 'Strategy Lead'
        assert jobs[1]['title'] == 'Ops Manager'


class TestParseHtmlJobs:
    """Tests for _parse_html_jobs."""

    def test_extracts_job_cards(self):
        """Job cards with data-id="job-card" are extracted."""
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(SAMPLE_HTML_CARDS, 'html.parser')

        jobs = _parse_html_jobs(soup)

        assert len(jobs) == 2
        assert jobs[0]['title'] == 'Strategy Lead'
        assert jobs[0]['company_name'] == 'Acme Inc'
        assert jobs[1]['title'] == 'Ops Manager'
        assert jobs[1]['company_name'] == 'Beta Corp'

    def test_handles_missing_title(self):
        """Card with no title element returns nothing."""
        from bs4 import BeautifulSoup
        html = '''
        <html><body>
            <div data-id="job-card">
                <a data-id="company-title" href="/company/x">NoTitleCo</a>
            </div>
        </body></html>
        '''
        soup = BeautifulSoup(html, 'html.parser')

        jobs = _parse_html_jobs(soup)
        assert len(jobs) == 0

    def test_handles_missing_company(self):
        """Card with no company element still returns the job."""
        from bs4 import BeautifulSoup
        html = '''
        <html><body>
            <div data-id="job-card">
                <a data-id="job-card-title" href="/job/solo-99">Solo Role</a>
            </div>
        </body></html>
        '''
        soup = BeautifulSoup(html, 'html.parser')

        jobs = _parse_html_jobs(soup)
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Solo Role'
        assert jobs[0]['company_name'] == ''


class TestExtractAtsFromApplyUrl:
    """Tests for extract_ats_from_apply_url."""

    def test_detects_greenhouse_url_directly(self):
        """Greenhouse URL is detected without an HTTP call."""
        result = extract_ats_from_apply_url('https://boards.greenhouse.io/acme/jobs/123')

        assert result is not None
        assert result['provider'] == 'greenhouse'
        assert result['token'] == 'acme'

    @patch('src.discovery.builtin._create_session')
    def test_follows_redirect_to_lever(self, mock_session_factory):
        """HEAD request that redirects to lever.co is detected."""
        session = MagicMock()
        mock_session_factory.return_value = session
        resp = MagicMock()
        resp.url = 'https://jobs.lever.co/coolstartup/abc-def'
        session.head.return_value = resp

        result = extract_ats_from_apply_url(
            'https://coolstartup.com/apply', session=session
        )

        assert result is not None
        assert result['provider'] == 'lever'
        assert result['token'] == 'coolstartup'

"""Tests for chiefofstaff.network discovery module."""

import json
from datetime import datetime, timezone, timedelta
from unittest.mock import patch, MagicMock
from xml.etree.ElementTree import Element, SubElement, tostring

import pytest

from src.discovery.chiefofstaff import (
    fetch_jobs,
    transform_job,
    _extract_jsonld,
    _extract_apply_url,
    _extract_location,
    _parse_date,
    _filter_active_jobs,
    _get_job_urls_from_sitemap,
    _get_job_urls_from_listings,
)

from bs4 import BeautifulSoup


# ─── Fixtures ────────────────────────────────────────────────────────────────

SAMPLE_JSONLD = {
    '@context': 'https://schema.org',
    '@type': 'JobPosting',
    'title': 'Chief of Staff',
    'datePosted': 'Feb 02, 2026',
    'validThrough': 'Dec 31, 2030',
    'description': 'Pearl Health is looking for Full-time Chief of Staff at New York, NY.',
    'hiringOrganization': {
        '@type': 'Organization',
        'name': 'Pearl Health',
        'sameAs': 'https://pearlhealth.com',
        'logo': 'https://cdn.example.com/logo.png',
    },
    'jobLocationType': 'TELECOMMUTE',
    'applicantLocationRequirements': {
        '@type': 'Country',
        'name': 'USA',
    },
    'jobLocation': {
        '@type': 'Place',
        'address': {
            '@type': 'PostalAddress',
            'streetAddress': 'New York',
            'addressLocality': 'New York',
            'addressCountry': 'US',
        },
    },
    'employmentType': 'FULL_TIME',
    'baseSalary': {
        '@type': 'MonetaryAmount',
        'currency': 'USD',
        'value': {
            '@type': 'QuantitativeValue',
            'minValue': 140000,
            'maxValue': 180000,
            'unitText': 'YEAR',
        },
    },
    'salaryCurrency': 'USD',
}

SAMPLE_JSONLD_MINIMAL = {
    '@type': 'JobPosting',
    'title': 'Strategy Lead',
}

SAMPLE_JSONLD_NO_SALARY = {
    '@type': 'JobPosting',
    'title': 'BizOps Manager',
    'hiringOrganization': {'name': 'TestCo'},
    'datePosted': 'Jan 15, 2026',
    'employmentType': 'FULL_TIME',
    'jobLocation': {
        'address': {
            'addressLocality': 'Austin',
            'addressRegion': 'TX',
        }
    },
}

DETAIL_URL = 'https://www.chiefofstaff.network/jobs/chief-of-staff-pearl-health-3qt'
APPLY_URL = 'https://jobs.ashbyhq.com/pearlhealth/abc123'


def _make_html_with_jsonld(json_ld_data, apply_href=''):
    """Build a minimal HTML page with JSON-LD and an apply link."""
    apply_link = ''
    if apply_href:
        apply_link = f'<a href="{apply_href}">Apply for this job</a>'
    return f'''
    <html>
    <head>
        <script type="application/ld+json">{json.dumps(json_ld_data)}</script>
    </head>
    <body>
        <h1>{json_ld_data.get("title", "")}</h1>
        {apply_link}
    </body>
    </html>
    '''


def _make_listing_html(job_slugs):
    """Build listing page HTML with job links."""
    links = '\n'.join(
        f'<div class="w-dyn-item"><a href="/jobs/{slug}">Job</a></div>'
        for slug in job_slugs
    )
    return f'<html><body><div class="w-dyn-list"><div class="w-dyn-items">{links}</div></div></body></html>'


def _make_sitemap_xml(urls):
    """Build a sitemap XML string."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>']
    lines.append('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">')
    for url in urls:
        lines.append(f'  <url><loc>{url}</loc></url>')
    lines.append('</urlset>')
    return '\n'.join(lines)


# ─── transform_job tests ────────────────────────────────────────────────────

class TestTransformJob:
    def test_basic_fields(self):
        result = transform_job(SAMPLE_JSONLD, DETAIL_URL, APPLY_URL)
        assert result['source'] == 'chiefofstaff_network'
        assert result['source_identifier'] == 'chiefofstaff.network'
        assert result['title'] == 'Chief of Staff'
        assert result['company_name'] == 'Pearl Health'
        assert result['is_remote'] is True
        assert result['employment_type'] == 'Full-Time'

    def test_salary_extraction(self):
        result = transform_job(SAMPLE_JSONLD, DETAIL_URL, APPLY_URL)
        assert result['salary_min'] == 140000
        assert result['salary_max'] == 180000
        assert result['salary_currency'] == 'USD'
        assert result['salary_text'] == '$140,000 - $180,000'

    def test_no_salary(self):
        result = transform_job(SAMPLE_JSONLD_NO_SALARY, DETAIL_URL)
        assert result['salary_min'] is None
        assert result['salary_max'] is None
        assert result['salary_text'] is None

    def test_location_extraction(self):
        result = transform_job(SAMPLE_JSONLD, DETAIL_URL, APPLY_URL)
        assert result['location'] == 'New York'

    def test_location_with_region(self):
        result = transform_job(SAMPLE_JSONLD_NO_SALARY, DETAIL_URL)
        assert result['location'] == 'Austin, TX'

    def test_apply_url_preferred(self):
        result = transform_job(SAMPLE_JSONLD, DETAIL_URL, APPLY_URL)
        assert result['apply_url'] == APPLY_URL

    def test_detail_url_fallback(self):
        result = transform_job(SAMPLE_JSONLD, DETAIL_URL, '')
        assert result['apply_url'] == DETAIL_URL

    def test_date_parsing(self):
        result = transform_job(SAMPLE_JSONLD, DETAIL_URL)
        assert result['posted_at'] == '2026-02-02T00:00:00Z'

    def test_minimal_posting(self):
        result = transform_job(SAMPLE_JSONLD_MINIMAL, DETAIL_URL)
        assert result['title'] == 'Strategy Lead'
        assert result['company_name'] == ''
        assert result['location'] == ''
        assert result['salary_min'] is None

    def test_no_title_returns_none(self):
        result = transform_job({'@type': 'JobPosting'}, DETAIL_URL)
        assert result is None

    def test_raw_payload_preserved(self):
        result = transform_job(SAMPLE_JSONLD, DETAIL_URL)
        assert result['raw_payload'] == SAMPLE_JSONLD

    def test_description_snippet(self):
        result = transform_job(SAMPLE_JSONLD, DETAIL_URL)
        assert 'Pearl Health' in result['description_snippet']


# ─── _extract_jsonld tests ──────────────────────────────────────────────────

class TestExtractJsonld:
    def test_extracts_job_posting(self):
        html = _make_html_with_jsonld(SAMPLE_JSONLD)
        soup = BeautifulSoup(html, 'html.parser')
        result = _extract_jsonld(soup)
        assert result['title'] == 'Chief of Staff'

    def test_ignores_non_job_posting(self):
        other = {'@type': 'Organization', 'name': 'Test'}
        html = _make_html_with_jsonld(other)
        soup = BeautifulSoup(html, 'html.parser')
        result = _extract_jsonld(soup)
        assert result is None

    def test_handles_invalid_json(self):
        html = '<html><head><script type="application/ld+json">not valid json</script></head></html>'
        soup = BeautifulSoup(html, 'html.parser')
        result = _extract_jsonld(soup)
        assert result is None

    def test_no_script_tags(self):
        soup = BeautifulSoup('<html><body></body></html>', 'html.parser')
        result = _extract_jsonld(soup)
        assert result is None


# ─── _extract_apply_url tests ───────────────────────────────────────────────

class TestExtractApplyUrl:
    def test_finds_greenhouse_link(self):
        html = '<html><body><a href="https://job-boards.greenhouse.io/testco/jobs/123">Apply</a></body></html>'
        soup = BeautifulSoup(html, 'html.parser')
        assert _extract_apply_url(soup) == 'https://job-boards.greenhouse.io/testco/jobs/123'

    def test_finds_ashby_link(self):
        html = '<html><body><a href="https://jobs.ashbyhq.com/testco/abc">View</a></body></html>'
        soup = BeautifulSoup(html, 'html.parser')
        assert _extract_apply_url(soup) == 'https://jobs.ashbyhq.com/testco/abc'

    def test_finds_paylocity_link(self):
        html = '<html><body><a href="https://recruiting.paylocity.com/Recruiting/Jobs/Details/123">Apply for this job</a></body></html>'
        soup = BeautifulSoup(html, 'html.parser')
        assert _extract_apply_url(soup) == 'https://recruiting.paylocity.com/Recruiting/Jobs/Details/123'

    def test_apply_text_fallback(self):
        html = '<html><body><a href="https://custom-ats.example.com/job/123">Apply Now</a></body></html>'
        soup = BeautifulSoup(html, 'html.parser')
        assert _extract_apply_url(soup) == 'https://custom-ats.example.com/job/123'

    def test_ignores_internal_links(self):
        html = '<html><body><a href="https://www.chiefofstaff.network/contact">Apply</a></body></html>'
        soup = BeautifulSoup(html, 'html.parser')
        assert _extract_apply_url(soup) == ''

    def test_no_apply_link(self):
        html = '<html><body><a href="/about">About Us</a></body></html>'
        soup = BeautifulSoup(html, 'html.parser')
        assert _extract_apply_url(soup) == ''


# ─── _extract_location tests ────────────────────────────────────────────────

class TestExtractLocation:
    def test_city_and_region(self):
        data = {'jobLocation': {'address': {'addressLocality': 'Austin', 'addressRegion': 'TX'}}}
        assert _extract_location(data) == 'Austin, TX'

    def test_city_only(self):
        data = {'jobLocation': {'address': {'addressLocality': 'Remote'}}}
        assert _extract_location(data) == 'Remote'

    def test_street_address_fallback(self):
        data = {'jobLocation': {'address': {'streetAddress': 'San Francisco Bay Area'}}}
        assert _extract_location(data) == 'San Francisco Bay Area'

    def test_string_location(self):
        data = {'jobLocation': 'New York, NY'}
        assert _extract_location(data) == 'New York, NY'

    def test_list_location(self):
        data = {'jobLocation': [{'address': {'addressLocality': 'Austin', 'addressRegion': 'TX'}}]}
        assert _extract_location(data) == 'Austin, TX'

    def test_empty(self):
        assert _extract_location({}) == ''
        assert _extract_location({'jobLocation': None}) == ''


# ─── _parse_date tests ──────────────────────────────────────────────────────

class TestParseDate:
    def test_cos_format(self):
        assert _parse_date('Feb 02, 2026') == '2026-02-02T00:00:00Z'

    def test_full_month(self):
        assert _parse_date('January 15, 2026') == '2026-01-15T00:00:00Z'

    def test_iso_passthrough(self):
        assert _parse_date('2026-02-02T00:00:00Z') == '2026-02-02T00:00:00Z'

    def test_slash_format(self):
        assert _parse_date('1/31/26') == '2026-01-31T00:00:00Z'

    def test_empty(self):
        assert _parse_date('') is None
        assert _parse_date(None) is None

    def test_unparseable(self):
        assert _parse_date('not a date') is None


# ─── _filter_active_jobs tests ──────────────────────────────────────────────

class TestFilterActiveJobs:
    def test_keeps_future_expiry(self):
        future = (datetime.now(timezone.utc) + timedelta(days=30)).strftime('%Y-%m-%dT00:00:00Z')
        jobs = [{'title': 'Active', '_valid_through': future}]
        assert len(_filter_active_jobs(jobs)) == 1

    def test_removes_past_expiry(self):
        past = (datetime.now(timezone.utc) - timedelta(days=1)).strftime('%Y-%m-%dT00:00:00Z')
        jobs = [{'title': 'Expired', '_valid_through': past}]
        assert len(_filter_active_jobs(jobs)) == 0

    def test_keeps_no_expiry(self):
        jobs = [{'title': 'No date', '_valid_through': None}]
        assert len(_filter_active_jobs(jobs)) == 1

    def test_keeps_unparseable_expiry(self):
        jobs = [{'title': 'Bad date', '_valid_through': 'not-a-date'}]
        assert len(_filter_active_jobs(jobs)) == 1


# ─── _get_job_urls_from_sitemap tests ───────────────────────────────────────

class TestGetJobUrlsFromSitemap:
    @patch('src.discovery.chiefofstaff.requests.get')
    def test_parses_sitemap(self, mock_get):
        xml = _make_sitemap_xml([
            'https://www.chiefofstaff.network/jobs/cos-testco-abc',
            'https://www.chiefofstaff.network/jobs/cos-other-xyz',
            'https://www.chiefofstaff.network/about',
        ])
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.content = xml.encode()
        mock_get.return_value = mock_resp

        urls = _get_job_urls_from_sitemap()
        assert len(urls) == 2
        assert all('/jobs/' in u for u in urls)

    @patch('src.discovery.chiefofstaff.requests.get')
    def test_404_returns_empty(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_get.return_value = mock_resp

        assert _get_job_urls_from_sitemap() == []

    @patch('src.discovery.chiefofstaff.requests.get')
    def test_timeout_returns_empty(self, mock_get):
        import requests
        mock_get.side_effect = requests.Timeout()
        assert _get_job_urls_from_sitemap() == []

    @patch('src.discovery.chiefofstaff.requests.get')
    def test_invalid_xml_returns_empty(self, mock_get):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.content = b'not xml at all'
        mock_get.return_value = mock_resp

        assert _get_job_urls_from_sitemap() == []


# ─── _get_job_urls_from_listings tests ──────────────────────────────────────

class TestGetJobUrlsFromListings:
    @patch('src.discovery.chiefofstaff.requests.Session')
    def test_extracts_job_urls(self, mock_session_cls):
        session = MagicMock()
        mock_session_cls.return_value = session

        html = _make_listing_html(['cos-testco-abc', 'cos-other-xyz'])
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.text = html
        session.get.return_value = mock_resp

        urls = _get_job_urls_from_listings()
        assert len(urls) == 2
        assert 'https://www.chiefofstaff.network/jobs/cos-testco-abc' in urls

    @patch('src.discovery.chiefofstaff.requests.Session')
    def test_stops_on_empty_page(self, mock_session_cls):
        session = MagicMock()
        mock_session_cls.return_value = session

        html_with_jobs = _make_listing_html(['cos-a', 'cos-b'])
        html_empty = '<html><body></body></html>'

        resp1 = MagicMock(status_code=200, text=html_with_jobs)
        resp2 = MagicMock(status_code=200, text=html_empty)
        session.get.side_effect = [resp1, resp2]

        urls = _get_job_urls_from_listings()
        assert len(urls) == 2

    @patch('src.discovery.chiefofstaff.requests.Session')
    def test_deduplicates_urls(self, mock_session_cls):
        session = MagicMock()
        mock_session_cls.return_value = session

        html = _make_listing_html(['cos-a', 'cos-a', 'cos-b'])
        mock_resp = MagicMock(status_code=200, text=html)
        session.get.return_value = mock_resp

        urls = _get_job_urls_from_listings()
        assert len(urls) == 2


# ─── fetch_jobs integration tests ───────────────────────────────────────────

class TestFetchJobs:
    @patch('src.discovery.chiefofstaff._fetch_job_detail')
    @patch('src.discovery.chiefofstaff._get_job_urls_from_sitemap')
    def test_end_to_end(self, mock_sitemap, mock_detail):
        mock_sitemap.return_value = [
            'https://www.chiefofstaff.network/jobs/cos-testco-abc',
        ]
        mock_detail.return_value = transform_job(
            SAMPLE_JSONLD,
            'https://www.chiefofstaff.network/jobs/cos-testco-abc',
            APPLY_URL,
        )

        jobs = fetch_jobs()
        assert len(jobs) == 1
        assert jobs[0]['title'] == 'Chief of Staff'
        assert jobs[0]['apply_url'] == APPLY_URL

    @patch('src.discovery.chiefofstaff._get_job_urls_from_listings')
    @patch('src.discovery.chiefofstaff._get_job_urls_from_sitemap')
    def test_falls_back_to_listings(self, mock_sitemap, mock_listings):
        mock_sitemap.return_value = []
        mock_listings.return_value = []

        jobs = fetch_jobs()
        assert jobs == []
        mock_listings.assert_called_once()

    @patch('src.discovery.chiefofstaff._get_job_urls_from_sitemap')
    def test_no_urls_returns_empty(self, mock_sitemap):
        mock_sitemap.return_value = []
        with patch('src.discovery.chiefofstaff._get_job_urls_from_listings', return_value=[]):
            jobs = fetch_jobs()
            assert jobs == []

    @patch('src.discovery.chiefofstaff._get_job_urls_from_sitemap')
    def test_timeout_returns_empty(self, mock_sitemap):
        import requests
        mock_sitemap.side_effect = requests.Timeout()

        jobs = fetch_jobs()
        assert jobs == []

    @patch('src.discovery.chiefofstaff._get_job_urls_from_sitemap')
    def test_generic_error_returns_empty(self, mock_sitemap):
        mock_sitemap.side_effect = RuntimeError("boom")

        jobs = fetch_jobs()
        assert jobs == []

    @patch('src.discovery.chiefofstaff._fetch_job_detail')
    @patch('src.discovery.chiefofstaff._get_job_urls_from_sitemap')
    def test_filters_expired_jobs(self, mock_sitemap, mock_detail):
        mock_sitemap.return_value = ['https://example.com/jobs/old']
        past = (datetime.now(timezone.utc) - timedelta(days=1)).strftime('%Y-%m-%dT00:00:00Z')
        expired_job = transform_job(SAMPLE_JSONLD, 'https://example.com/jobs/old', APPLY_URL)
        expired_job['_valid_through'] = past
        mock_detail.return_value = expired_job

        jobs = fetch_jobs()
        assert len(jobs) == 0

    @patch('src.discovery.chiefofstaff._fetch_job_detail')
    @patch('src.discovery.chiefofstaff._get_job_urls_from_sitemap')
    def test_skips_failed_details(self, mock_sitemap, mock_detail):
        mock_sitemap.return_value = [
            'https://example.com/jobs/a',
            'https://example.com/jobs/b',
        ]
        good_job = transform_job(SAMPLE_JSONLD, 'https://example.com/jobs/a', APPLY_URL)
        mock_detail.side_effect = [good_job, None]

        jobs = fetch_jobs()
        assert len(jobs) == 1
